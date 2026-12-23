"""saldo.json do runner (opt-in ODT_SALDO_JSON, DEMO, USD, so leitura).

Grava o saldo DEMO que o runner JA conhece, sem request extra:
  boot   : retorno do session.balance() (leitura) apos a sessao verificada;
  BUY    : balance_after do recibo;
  settle : saldo anterior + sell_price do contrato liquidado
           (idempotente por contrato, bug 16).
Escrita atomica. Falha nunca derruba o runner: conta em _FALHAS.
O relay le com le_saldo(): saldo mais velho que max_idade_s = None
("sem dado"), nunca valor velho como atual.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import time
from decimal import Decimal
from pathlib import Path

from engine.ops.filelock import file_lock
from engine.ops.linkguard import is_link

NOME = 'saldo.json'
MAX_IDADE_S = 600
_FALHAS = {'grava': 0, 'le': 0}


def _num(v):
    if isinstance(v, bool):
        return None
    try:
        x = float(Decimal(str(v)))
    except Exception:
        return None
    if not math.isfinite(x) or x < 0 or x > 1e9:
        return None
    return x


_MAX_SETTLES = 64


def _chave_settle(contract_id):
    # Bug 16: chave de idempotencia do settle sem gravar o id do
    # contrato em claro no arquivo (so o hash, truncado).
    if type(contract_id) is not int or isinstance(contract_id, bool) \
            or contract_id <= 0:
        return None
    return hashlib.sha256(str(contract_id).encode()).hexdigest()[:16]


def _settles_validos(d):
    v = d.get('settles_aplicados') if type(d) is dict else None
    if type(v) is not list:
        return []
    return [x for x in v if type(x) is str
            and len(x) == 16
            and all(c in '0123456789abcdef' for c in x)][-_MAX_SETTLES:]


def _grava(work_root, saldo, fonte, agora, settles=None):
    root = Path(work_root)
    alvo = root / NOME
    try:
        if is_link(root) or is_link(alvo):
            _FALHAS['grava'] += 1
            return False
        dados = {'saldo_demo': round(saldo, 2),
                 'ts_epoch': int(agora if agora is not None else time.time()),
                 'fonte': fonte, 'environment': 'demo', 'currency': 'USD'}
        # Bug 16: as chaves de settle ja aplicados sobrevivem a
        # boot/recibo (o saldo novo ja inclui aqueles creditos);
        # sem isso, reconciliar de novo somava o sell_price outra vez
        # e o proximo boot derrubava o saldo sem trade no dia.
        if settles is None:
            base = _le_base(work_root)
            settles = _settles_validos(base) if base else []
        if settles:
            dados['settles_aplicados'] = settles[-_MAX_SETTLES:]
        tmp = root / (NOME + '.tmp')
        tmp.write_text(json.dumps(dados), encoding='utf-8')
        os.replace(tmp, alvo)
        return True
    except OSError:
        _FALHAS['grava'] += 1
        return False


@contextlib.contextmanager
def _lock_saldo(work_root):
    # Item 16: boot/recibo/settle sao read-modify-write do mesmo
    # arquivo. Sem serializar entre threads/processos, dois settles
    # concorrentes podiam ler a mesma base e um credito sumir (ou a
    # chave de idempotencia ser perdida). Lock indisponivel falha
    # fechado: nao grava sem lock.
    root = Path(work_root)
    if is_link(root):
        raise OSError('work_root_link')
    with file_lock(root / (NOME + '.lock')):
        yield


def grava_boot(work_root, retorno, *, environment, agora=None):
    """retorno = dict de session.balance() (balance, currency)."""
    if environment != 'demo' or type(retorno) is not dict:
        return False
    if retorno.get('currency') != 'USD':
        return False
    v = _num(retorno.get('balance'))
    if v is None:
        return False
    try:
        with _lock_saldo(work_root):
            return _grava(work_root, v, 'balance_boot', agora)
    except Exception:
        _FALHAS['grava'] += 1
        return False


def grava_recibo(work_root, raw_recibo, *, agora=None):
    """raw_recibo = JSON do recibo do BUY (campo buy.balance_after).
    So atualiza se ja existe base DEMO/USD (boot gravou)."""
    try:
        d = json.loads(raw_recibo) if not isinstance(
            raw_recibo, dict) else raw_recibo
        v = _num(d['buy']['balance_after'])
    except (ValueError, KeyError, TypeError):
        return False
    if v is None:
        return False
    try:
        with _lock_saldo(work_root):
            if _le_base(work_root) is None:
                return False
            return _grava(work_root, v, 'buy_balance_after', agora)
    except Exception:
        _FALHAS['grava'] += 1
        return False


def aplica_settle(work_root, sell_price, *, agora=None, contract_id=None):
    sp = _num(sell_price)
    if sp is None:
        return False
    try:
        with _lock_saldo(work_root):
            return _aplica_settle_locked(
                work_root, sp, agora=agora, contract_id=contract_id)
    except Exception:
        _FALHAS['grava'] += 1
        return False


def _aplica_settle_locked(work_root, sp, *, agora=None,
                          contract_id=None):
    base = _le_base(work_root)
    if base is None:
        return False
    # Bug 16: settle e idempotente por contrato. Retry do poll,
    # reconciliacao pos-boot (saldo do boot ja com o credito) ou os
    # dois caminhos de liquidacao nao somam o sell_price duas vezes;
    # sem contract_id (chamada legada) mantem o comportamento antigo.
    chave = _chave_settle(contract_id)
    settles = _settles_validos(base)
    if chave is not None:
        if chave in settles:
            return False
        settles = (settles + [chave])[-_MAX_SETTLES:]
    return _grava(work_root, base['saldo_demo'] + sp, 'settle', agora,
                  settles=settles)


def _le_base(work_root):
    alvo = Path(work_root) / NOME
    try:
        if is_link(alvo):
            return None
        d = json.loads(alvo.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if (type(d) is not dict or d.get('environment') != 'demo'
            or d.get('currency') != 'USD'
            or _num(d.get('saldo_demo')) is None
            or type(d.get('ts_epoch')) is not int):
        return None
    return d


def le_saldo(work_root, *, agora=None, max_idade_s=MAX_IDADE_S):
    """(saldo, ts_epoch) ou None (ausente, invalido, velho ou futuro)."""
    d = _le_base(work_root)
    if d is None:
        return None
    t = float(agora if agora is not None else time.time())
    idade = t - d['ts_epoch']
    if idade > max_idade_s or idade < -60:
        return None
    return float(d['saldo_demo']), d['ts_epoch']


def ultimo_saldo(work_root):
    """(saldo, ts_epoch) do ultimo saldo.json valido (DEMO/USD), SEM limite
    de idade. So exibicao: quem usa deve mostrar o horario (ODT_SALDO_ULTIMO).
    Ausente/invalido/futuro = None (nunca inventa)."""
    d = _le_base(work_root)
    if d is None or d['ts_epoch'] > time.time() + 60:
        return None
    return float(d['saldo_demo']), d['ts_epoch']
