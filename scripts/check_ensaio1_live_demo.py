"""Checker dedicado do ensaio 1 (t1c): 1 ordem DEMO de US$1 no R_100.

Tres modos, todos fail-closed e sem segredos/identificadores em log:

--pre   Trava ANTES do despacho (decisão registrada, verificado na fonte):
        aborta se o pin/login_id nao tiver a FORMA de um identificador
        de conta (t1e, decisão registrada: a prova de DEMO e a resposta
        autenticada (is_virtual=1/conta demo + USD + id==pin); o
        prefixo VRTC/VRW/DOT NAO e mais trava, fica apenas logado), se o stake EFETIVO
        do runner nao for exatamente 1 (modulo importado, sem override por
        CLI), se a sessao DEMO dedicada nao verificar (demo/USD/active) ou
        se a sonda autenticada (balance) falhar. A sessao amarra a conta
        ao pin (account_id==pin na resposta de balance; classificacao
        demo/USD/active verificada no connect): a identidade conferida
        aqui e a MESMA que o --post amarra ao despacho via account_ref
        derivado (HMAC estavel, nunca logado).
        Saida 0 = liberado; qualquer falha = saida 1 (controlador ABORTA
        antes de qualquer buy).

--post  Audita os artefatos de UMA sessao (uma ou mais subidas):
        SEMPRE audita o banco (tambem no INCONCLUSIVO: 0 ordens, 0
        decisoes aprovadas, 0 intents nao terminais, outbox vazio).
        No settled, a cadeia inteira pelo MESMO ciclo: linha aprovada do
        cycle-log (signal.id+epoch) <-> decisao/sinal no banco; cycle_id
        REAL da linha dispatch_validated (t1c, Driver na revisao do t1b:
        a producao ancora no fechamento do candle de 60s confirmado em
        E-60, reserva o sinal ANTES da borda em E-1,5s e despacha em
        E..E+5 — nunca derivar da grade de 900s) cruzada com a borda, o
        epoch da reserva e os votos dos 11 papeis na MESMA cycle_id;
        ordem/intent/contrato; evidencia com conta=DEMO, resultado
        coerente com o SINAL do P&L, symbol/direction/decision_numeric_id
        batendo com o banco, profit_table nao vazio; espelho ops
        consistente; P&L identico evidencia=intent=espelho.
        Com --pin: o account_ref da intent precisa ser o ref derivado do
        MESMO pin validado no --pre (identidade amarrada ao despacho).
        Com --dry (t1c, decisão registrada, verificado na fonte): valida o
        ensaio DRY-dispatch — fluxo real ate o dispatch_validated, 0
        ordens, reserva resolvida sem compra, mesma cadeia de ciclo —
        sem exigir evidencia/espelho de ordem (proibidos no dry).
        Saida 0 = cadeia completa; 2 = INCONCLUSIVO auditado; 1 = FALHA;
        3 = revisao manual.

--audit-empty
        Gate de relancamento do controlador (t1c): SOMENTE uma
        janela SEM SINAL pode ser repetida. Audita o banco entre
        tentativas: 0 ordens, 0 intents nao terminais, outbox vazio;
        decisao aprovada DEMO recusada sem ordem nao suja (bug 22).
        Saida 0 = limpo; 1 = sujo (PARAR, revisao manual, nunca novo
        runner negociador).

        t1d : no --dry, status sem sinal/teto
        (no_signal_documented, market_closed,
        feed_unavailable_persistent, stopped_by_owner) = INCONCLUSIVO
        auditado (rc 2, 0 ordens/0 pendencias/0 intent reservado),
        NUNCA falha de software so por nao haver sinal; intent
        reservado ou pendencia SEGUE falhando.

--emite-dry-evidence / --valida-dry-evidence (t1d, Driver via parent
        02:57:38; decisão registrada quer o DRIVER liberando o BUY so depois
        do dry real aceito — NADA de fluxo automatico dry->buy):
        a etapa Dry termina com um manifesto INTEGRO da evidencia
        (schema, status dry_ok, code-hash do commit, account_ref
        derivado do pin — HMAC estavel, nunca o pin —, trial_id e
        sha256 do zip); a etapa Buy EXIGE -DryEvidence e so roda com
        manifesto valido: dry_ok, MESMO commit, MESMA conta e zip com
        sha exato (adulteracao = recusa). O BUY roda em ciclo NOVO
        (trial novo; nunca reutiliza sinal/reserva do dry).

Nenhum teste antigo e alterado; este arquivo e ADITIVO.
"""
import argparse
import asyncio
import hashlib
import hmac
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.ops.demo_guard import RealModeBlocked, assert_demo_loginid
from engine.agents.directional_contract import (AGENT_IDS, ABSENCE,
                                                ABSTAIN_CODES)
from engine.storage.forex_operation_json import load_operation
from engine.storage.forex_operation_json import _FOREX_SYMBOLS
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112

# v22x37k: pares forex que o checker reconhece = 3 majors legados + os 25
# do universo aprovado (mesma lista do runner). Nenhum simbolo fora dela
# (nem R_100) e aceito como forex; so R_100 segue como sintetico.
_FOREX_CHECKER = frozenset(_FOREX_SYMBOLS) | FOREX_UNIVERSE_20261112

STAKE_ESPERADO = 1
DURACAO_ESPERADA_S = 900
GRADE_S = 900
JANELA_ENTRADA_S = 65          # ENTRY_WINDOW_S (60) + tolerancia do dispatch (5)
RESULTADOS = frozenset(('win', 'loss', 'neutral'))
STATUS_INCONCLUSIVO = frozenset(
    ('no_signal_documented', 'market_closed', 'feed_unavailable_persistent'))
STATUS_FALHA_RUNNER = frozenset(
    ('session_failed', 'llm_unavailable', 'config_invalid',
     'llm_config_missing', 'session_config_missing', 'startup_drain_failed',
     'feed_pump_failed', 'error', 'stop_failed_manual_review'))
STATUS_REVISAO = frozenset(
    ('manual_review_unknown', 'manual_review_reconnect_diverged'))
INTENT_TERMINAL = frozenset(('settled', 'resolved_no_buy'))
ORDER_TERMINAL = frozenset(('won', 'lost', 'sold'))


def _emit(status, **extra):
    print(json.dumps(dict(status=status, **extra), allow_nan=False,
                     sort_keys=True))
    return {'settled': 0, 'pre_ok': 0, 'inconclusive': 2,
            'manual_review': 3, 'dry_ok': 0, 'audit_empty_ok': 0,
            'dry_evidence_emitida': 0, 'dry_evidence_ok': 0,
            'symbol_ok': 0}.get(
        status, 1)


def _decimal(valor):
    try:
        return Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _carrega_runner(runner_path):
    """Importa o runner como modulo (efeitos so de importacao) e devolve o
    modulo; None se ilegivel."""
    try:
        spec = importlib.util.spec_from_file_location('runner_t1', runner_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def verifica_stake_runner(runner_path):
    """Stake EFETIVO: a constante STAKE do modulo importado precisa ser
    exatamente 1 E o runner nao pode aceitar override de stake por CLI."""
    mod = _carrega_runner(runner_path)
    if mod is None:
        return False
    stake = getattr(mod, 'STAKE', None)
    if type(stake) not in (int, float) or stake != 1:
        return False
    try:
        src = Path(runner_path).read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return False
    return "--stake" not in src


def _escopo_ns(symbol):
    """t2b (decisão registrada): namespace do escopo por classe de ativo,
    mesma regra do runner (aceite_1_live_demo._scope_ns): sintetico
    somente para R_100; pares forex usam ':forex:'. Match exato."""
    return 'forex' if symbol in _FOREX_CHECKER else 'synthetic_index'


def account_ref_esperado(pin):
    """Ref ESTAVEL da conta (mesma derivacao do runner; nunca logado)."""
    local_key = hmac.new(b'omnidayt-demo-local-key-v1',
                         ('deriv:demo:' + pin).encode(),
                         hashlib.sha256).digest()
    return 'dot-' + hmac.new(local_key, ('deriv:demo:' + pin).encode(),
                             hashlib.sha256).hexdigest()[:32]


async def verifica_pre(pin, *, session_factory, runner_path):
    """Trava pre-despacho. Devolve (ok, motivos). NUNCA loga o pin."""
    motivos = []
    try:
        assert_demo_loginid(pin)
    except RealModeBlocked:
        motivos.append('login_id_invalido')
    if not verifica_stake_runner(runner_path):
        motivos.append('stake_diferente_de_1')
    if motivos:
        return False, motivos
    session = session_factory()
    try:
        auth = await session.connect_and_verify()
        if (type(auth) is not dict or auth.get('environment') != 'demo'
                or auth.get('verified') is not True):
            motivos.append('sessao_demo_nao_verificada')
        else:
            await session.balance()   # sonda autenticada; valor nunca logado
    except Exception:
        if 'sessao_demo_nao_verificada' not in motivos:
            motivos.append('sessao_demo_nao_verificada')
    finally:
        try:
            await session.close()
        except Exception:
            pass
    return (not motivos), motivos


def _le_stdout_json(path):
    try:
        linhas = [ln for ln in Path(path).read_text(encoding='utf-8').splitlines()
                  if ln.strip()]
    except OSError:
        return None
    for linha in reversed(linhas):
        try:
            obj = json.loads(linha)
        except ValueError:
            continue
        if type(obj) is dict and type(obj.get('status')) is str:
            return obj
    return None


def _linhas_jsonl(path):
    try:
        out = []
        for ln in Path(path).read_text(encoding='utf-8').splitlines():
            if ln.strip():
                out.append(json.loads(ln))
        return out
    except (OSError, ValueError):
        return None


def _audita_banco(db_path, motivos):
    """Leitura ro do banco do ensaio. Devolve dict com decisao aprovada,
    TODAS as ordens, intents e outbox (auditoria vale para QUALQUER
    desfecho, inclusive INCONCLUSIVO)."""
    try:
        conn = sqlite3.connect('file:%s?mode=ro' % Path(db_path), uri=True)
    except sqlite3.Error:
        motivos.append('db_ilegivel')
        return None
    try:
        conn.row_factory = sqlite3.Row
        return dict(
            aprovadas=conn.execute(
                'SELECT id,signal_id,direction,duration_s,approved,stake,conta,'
                'reasons '
                'FROM decisions WHERE approved=1').fetchall(),
            ordens=conn.execute(
                'SELECT id,decision_id,contract_id,status FROM orders').fetchall(),
            intents=conn.execute(
                'SELECT scope,state,decision_id,contract_id,settle_profit,'
                'settle_status FROM order_intents').fetchall(),
            outbox=conn.execute(
                'SELECT contract_id FROM forex_demo_terminal_outbox').fetchall(),
            sinais={r['id']: r for r in conn.execute(
                'SELECT id,symbol,epoch FROM signals').fetchall()},
        )
    except sqlite3.Error:
        motivos.append('db_consulta_falhou')
        return None
    finally:
        conn.close()


def _aprovada_recusada_sem_ordem(banco, dec):
    """Bug 22: decisao aprovada DEMO recusada a jusante (payout,
    direcao oposta, gate de limite/HALT) sem ordem NAO suja o banco do
    trial: conta DEMO, nenhuma ordem ligada, nenhum intent ligado fora
    de resolved_no_buy sem contrato. Qualquer duvida (conta
    REAL, ordem, intent pendente/com contrato) = False (segue sujo,
    fail-closed). Nada e apagado nem reescrito: o audit reconhece o
    estado terminal real e o relancamento segue sozinho."""
    if dec['conta'] != 'DEMO':
        return False
    if any(o['decision_id'] == dec['id'] for o in banco['ordens']):
        return False
    for intent in banco['intents']:
        if intent['decision_id'] != dec['id']:
            continue
        if intent['state'] != 'resolved_no_buy':
            return False
        if intent['contract_id'] is not None:
            return False
    return True


def _audita_vazio(banco, motivos):
    """INCONCLUSIVO so vale com ZERO ordem e ZERO pendencia. Decisao
    aprovada DEMO recusada sem ordem (bug 22) nao e pendencia."""
    if banco is None:
        return
    if any(not _aprovada_recusada_sem_ordem(banco, d)
           for d in banco['aprovadas']):
        motivos.append('inconclusivo_com_decisao_aprovada')
    if banco['ordens']:
        motivos.append('inconclusivo_com_ordem')
    pendentes = [i for i in banco['intents'] if i['state'] not in INTENT_TERMINAL]
    if pendentes:
        motivos.append('inconclusivo_com_intent_pendente')
    if banco['outbox']:
        motivos.append('inconclusivo_com_outbox')


def _parse_cycle_id(cycle_id, symbol):
    """Valida a FORMA da cycle_id real (t1c): symbol:ancora:borda com a
    borda na grade de 900s e a ancora na grade de 60s em um dos dois
    fechamentos que a producao usa: E-60 (universo legado) ou E-120
    (universo forex completo, candle alvo de 120s antes da borda).
    Qualquer outra ancora (E-900, E-180, fora da grade de 60s) segue
    rejeitada. Devolve (ancora, borda) ou None."""
    if type(cycle_id) is not str:
        return None
    partes = cycle_id.split(':')
    if len(partes) != 3 or partes[0] != symbol:
        return None
    try:
        ancora = int(partes[1])
        borda = int(partes[2])
    except ValueError:
        return None
    if ancora % 60 != 0 or borda % GRADE_S != 0 or borda <= 0:
        return None
    # E-120 e a ancora do universo forex completo; o legado (incl.
    # sintetico) segue so E-60.
    permitidas = (borda - 60,) if symbol == 'R_100' \
        else (borda - 60, borda - 120)
    if ancora not in permitidas:
        return None
    return ancora, borda


def _verifica_ciclo(work_root, clog, dec, sinal, symbol, motivos,
                    disp_par=None):
    """Cycle_id REAL da linha dispatch_validated, cruzada com a borda, o
    epoch da reserva (ANTES da borda) e a linha aprovada do sinal.
    Devolve a cycle_id validada ou None."""
    if clog is None:
        motivos.append('cycle_log_ilegivel')
        return None
    if dec is None or sinal is None:
        return None
    aprovadas_log = [l for l in clog
                     if type(l) is dict and l.get('approved') is True
                     and type(l.get('signal')) is dict
                     and l['signal'].get('id') == dec['signal_id']
                     and l['signal'].get('epoch') == sinal['epoch']]
    if len(aprovadas_log) != 1:
        motivos.append('cycle_log_sem_ciclo_aprovado')
        return None
    disp = [l for l in clog
            if type(l) is dict and l.get('approved') is True
            and l.get('gate_reason') == 'dispatch_validated']
    if disp_par is not None:
        # Item 8 (#237): dry com N pares na borda - 1 dispatch_validated
        # POR par; duplicata no MESMO par segue reprovando abaixo.
        disp = [l for l in disp if l.get('symbol') == disp_par]
    if not disp:
        motivos.append('dispatch_validated_ausente')
        return None
    if len(disp) != 1:
        motivos.append('dispatch_validated_multiplo')
        return None
    linha = disp[0]
    par = _parse_cycle_id(linha.get('cycle_id'), symbol)
    troca_valida = False
    if par is None:
        # decisão registrada: troca por payout muda o par comprado e o cycle_id
        # segue o par original. Aceita SO com a troca registrada: uma
        # unica linha par_trocado (de = par do cycle_id, para = par
        # despachado) no mesmo cycle-log. Sem ela, segue invalido.
        # decisão registrada: N linhas par_trocado valem, desde que TODAS
        # (as que levam ao par despachado) tragam votos do proprio par
        # final (par_trocado_votos_proprios == 'sim') e o mesmo 'de'.
        # Troca sem voto proprio segue reprovando.
        trocas = [l for l in clog
                  if type(l) is dict and l.get('approved') is True
                  and l.get('gate_reason') == 'par_trocado'
                  and l.get('par_trocado_para') == symbol
                  and type(l.get('par_trocado_de')) is str]
        if (trocas
                and all(t.get('par_trocado_votos_proprios') == 'sim'
                        for t in trocas)
                and len({t['par_trocado_de'] for t in trocas}) == 1
                and trocas[0]['par_trocado_de'] != symbol):
            par = _parse_cycle_id(linha.get('cycle_id'),
                                  trocas[0]['par_trocado_de'])
            troca_valida = True
    if par is None:
        motivos.append('cycle_id_invalido')
        return None
    _, borda = par
    if linha.get('symbol') not in (None, symbol):
        motivos.append('dispatch_simbolo_diverge')
    if linha.get('direction') not in (None, dec['direction']):
        motivos.append('dispatch_direcao_diverge')
    atraso = linha.get('atraso_s')
    if (type(atraso) not in (int, float) or type(atraso) is bool
            or not (0 <= atraso <= 5)):
        motivos.append('dispatch_fora_da_janela_de_entrada')
    epoch = sinal['epoch']
    if type(epoch) is not int or not (borda - 30 <= epoch < borda):
        motivos.append('sinal_fora_da_janela_de_reserva')
    if (aprovadas_log[0].get('cycle_id') is not None
            and aprovadas_log[0]['cycle_id'] != linha['cycle_id']):
        motivos.append('cycle_id_diverge_do_ciclo_aprovado')
    if troca_valida:
        # Votos do par FINAL: cycle_id da propria coleta dele na borda
        # (collect_window do par despachado) que tenha linha de votos.
        ids_final = [l.get('cycle_id') for l in clog
                     if type(l) is dict
                     and l.get('gate_reason') == 'collect_window'
                     and l.get('symbol') == symbol
                     and type(l.get('cycle_id')) is str]
        com_votos = set()
        for arq in sorted(Path(work_root).glob('votes-*.jsonl')):
            for lv in (_linhas_jsonl(arq) or []):
                if type(lv) is dict and lv.get('cycle_id') in ids_final:
                    com_votos.add(lv.get('cycle_id'))
        if not com_votos:
            return None
        return sorted(com_votos)[-1]
    return linha['cycle_id']


# frente 1: os 11 votam CALL/PUT/ESPERAR. Tokei (gate) e Atlas
# (modificador) seguem tambem no bloco separado 'controles' com a
# leitura do guard/ajuste, alem do voto direcional deles.
_CONTROLES = ('entry_timer', 'analyst_context_score')
PAPEIS_VOTANTES = tuple(AGENT_IDS)


ORIGEM_FALLBACK_CEGO = 'sem_par_aprovado_ultimo_candle'


def _ramo_cego_sem_votos(work_root, clog, dec, ciclo_id):
    """v22x37 (proposta B, so DRY): o FALLBACK_FORCADO sem par aprovado
    despacha EURUSD na direcao do ultimo candle fechado, SEM votos
    proprios (desenho v22x37a). So vale quando TODAS as tres provas
    estao no cycle-log/votes: (1) linha do dispatch com este cycle_id e
    fallback_origem sem_par_aprovado_ultimo_candle; (2) linha aprovada do
    sinal da decisao com quorum_forcado=sim e votes vazio; (3) nenhuma
    linha de votes-*.jsonl com este cycle_id. Qualquer outra coisa
    devolve False e segue a verificacao estrita de votos."""
    if type(clog) is not list or dec is None or type(ciclo_id) is not str:
        return False
    disp = [l for l in clog
            if type(l) is dict and l.get('approved') is True
            and l.get('gate_reason') == 'FALLBACK_FORCADO'
            and l.get('fallback_origem') == ORIGEM_FALLBACK_CEGO
            and l.get('cycle_id') == ciclo_id]
    if len(disp) != 1:
        return False
    sinais = [l for l in clog
              if type(l) is dict and l.get('approved') is True
              and type(l.get('signal')) is dict
              and l['signal'].get('id') == dec['signal_id']
              and l.get('quorum_forcado') == 'sim'
              and l.get('votes') == {}]
    if len(sinais) != 1:
        return False
    arquivos = sorted(Path(work_root).glob('votes-*.jsonl'))
    for arq in arquivos:
        linhas = _linhas_jsonl(arq)
        if linhas is None:
            return False
        for linha in linhas:
            if type(linha) is dict and linha.get('cycle_id') == ciclo_id:
                return False
    return True


def _verifica_votos(work_root, cycle_id, motivos, *, symbol='R_100'):
    """11 votos direcionais (frente 1) + gate do Tokei (pass e
    reason) + modificador do Atlas (valor aplicado), na MESMA linha
    do export de votos (logo, MESMA cycle_id)."""
    arquivos = sorted(Path(work_root).glob('votes-*.jsonl'))
    if not arquivos:
        motivos.append('votes_jsonl_ausente')
        return
    linha_ciclo = None
    for arq in arquivos:
        linhas = _linhas_jsonl(arq)
        if linhas is None:
            motivos.append('votes_jsonl_ilegivel')
            return
        for linha in linhas:
            if type(linha) is dict and linha.get('cycle_id') == cycle_id:
                linha_ciclo = linha
    if linha_ciclo is None:
        motivos.append('cycle_id_sem_votos')
        return
    votos = linha_ciclo.get('votes')
    if type(votos) is not dict:
        motivos.append('votes_shape_invalida')
        return
    if [p for p in PAPEIS_VOTANTES if p not in votos]:
        motivos.append('papeis_faltando')
        return
    for papel in PAPEIS_VOTANTES:
        voto = votos[papel]
        if type(voto) is not dict:
            motivos.append('voto_shape_invalida')
            return
        direcao = voto.get('direction')
        if direcao is None:
            # Abstencao documentada (contrato direcional): confidence
            # None e reason_code na colecao ABSENCE; em sintetico o
            # analyst_news abstem exatamente com no_news_for_synthetic
            # (registro: abstencao esperada, nao erro).
            razao = voto.get('reason_code')
            if papel == 'analyst_news':
                # Driver 04:31 (DRY 04:30 reprovado): a regra do
                # sintetico NAO se aplica a Forex - o runtime Forex
                # (Fumi) abstem com os reason_codes legitimos de
                # directional_contract (ABSTAIN_CODES + news_stale,
                # todos em ABSENCE). Sintetico intacto; fora dessas
                # duas colecoes segue reprovando.
                if _escopo_ns(symbol) == 'forex':
                    legitimos = ABSTAIN_CODES | frozenset(('news_stale',))
                    if razao not in legitimos:
                        motivos.append('abstencao_news_sem_reason_code')
                        return
                elif razao != 'no_news_for_synthetic':
                    motivos.append('abstencao_news_sem_reason_code')
                    return
            if voto.get('confidence') is not None or razao not in ABSENCE:
                motivos.append('voto_sem_direcao_nem_abstencao')
                return
        elif not (type(direcao) is str and direcao):
            motivos.append('voto_sem_direcao_nem_abstencao')
            return
    # Controles na MESMA linha (mesma cycle_id): gate do Tokei com
    # pass (bool) e reason, e modificador do Atlas com o valor aplicado.
    controles = linha_ciclo.get('controles')
    if type(controles) is not dict:
        motivos.append('papeis_faltando')
        return
    tokei = controles.get('entry_timer')
    atlas = controles.get('analyst_context_score')
    if type(tokei) is not dict or type(atlas) is not dict:
        motivos.append('papeis_faltando')
        return
    if (type(tokei.get('block_new_entries')) is not bool
            or type(tokei.get('reason_code')) is not str
            or not tokei['reason_code']):
        motivos.append('gate_tokei_sem_pass_ou_reason')
        return
    # t1e (registro:26 item 2, decisão registrada): o registro e o
    # valor APLICADO - ajuste SEMPRE numerico (0.0 quando nao aplicado)
    # e motivo exato SEMPRE documentado, disponivel ou nao; ajuste real
    # (!= 0) exige a confianca efetivamente usada.
    ajuste = atlas.get('adjustment')
    motivo_atlas = atlas.get('reason')
    if (type(ajuste) not in (int, float) or type(ajuste) is bool
            or type(motivo_atlas) is not str or not motivo_atlas):
        motivos.append('modificador_atlas_sem_valor')
        return
    if ajuste != 0 and (type(atlas.get('adjusted_confidence'))
                        not in (int, float)
                        or type(atlas.get('adjusted_confidence')) is bool):
        motivos.append('modificador_atlas_sem_valor')
        return


def verifica_post(work_root, db_path, stdout_path, *, symbol='R_100', pin=None,
                  dry=False):
    """Confere a cadeia completa de UMA sessao. Devolve (status, motivos)."""
    motivos = []
    saida = _le_stdout_json(stdout_path)
    if saida is None:
        return 'failed', ['stdout_sem_status_json']
    st = saida['status']
    if dry:
        return _verifica_dry(work_root, db_path, saida, st, symbol=symbol,
                             pin=pin)
    if st in STATUS_REVISAO:
        return 'manual_review', [st]
    if st in STATUS_FALHA_RUNNER:
        return 'failed', [st]
    if st not in STATUS_INCONCLUSIVO and st != 'settled':
        return 'failed', ['status_desconhecido']

    banco = _audita_banco(db_path, motivos)
    if banco is None:
        return 'failed', motivos

    if st in STATUS_INCONCLUSIVO:
        _audita_vazio(banco, motivos)
        if saida.get('orders_sent') not in (0, None):
            motivos.append('inconclusivo_com_orders_sent')
        return ('inconclusive' if not motivos else 'failed'), motivos

    if saida.get('orders_sent') != 1:
        motivos.append('orders_sent_diferente_de_1')

    # --- decisao aprovada: exatamente 1, US$1, 900s, conta DEMO ---
    aprovadas = banco['aprovadas']
    if len(aprovadas) != 1:
        motivos.append('decisoes_aprovadas_diferente_de_1')
        dec = None
    else:
        dec = aprovadas[0]
        if float(dec['stake']) != float(STAKE_ESPERADO):
            motivos.append('stake_decisao_diferente_de_1')
        if dec['duration_s'] != DURACAO_ESPERADA_S:
            motivos.append('duracao_diferente_de_900')
        if dec['conta'] != 'DEMO':
            motivos.append('decisao_conta_nao_demo')

    # --- TODAS as ordens do banco: exatamente 1, terminal, da decisao ---
    ordens = banco['ordens']
    ordem = None
    if len(ordens) != 1:
        motivos.append('ordens_diferente_de_1')
    else:
        ordem = ordens[0]
        if dec is not None and ordem['decision_id'] != dec['id']:
            motivos.append('ordem_nao_ligada_a_decisao')
        if type(ordem['contract_id']) is not int:
            motivos.append('ordem_sem_contract_id')
        if ordem['status'] not in ORDER_TERMINAL:
            motivos.append('ordem_nao_terminal')

    # --- intents: todas terminais; a settled casa o contrato e o P&L ---
    intents = banco['intents']
    if [i for i in intents if i['state'] not in INTENT_TERMINAL]:
        motivos.append('intent_nao_terminal')
    liquidadas = [i for i in intents if i['state'] == 'settled'
                  and i['contract_id'] is not None]
    if ordem is not None:
        if len(liquidadas) != 1 or liquidadas[0]['contract_id'] != ordem['contract_id']:
            motivos.append('intent_settled_nao_casa_com_ordem')
        else:
            if dec is not None and liquidadas[0]['decision_id'] != dec['id']:
                motivos.append('intent_nao_ligada_a_decisao')
            if _decimal(liquidadas[0]['settle_profit']) is None \
                    or not liquidadas[0]['settle_status']:
                motivos.append('intent_sem_resultado_ou_pnl')
    # --- outbox: nenhum contrato estranho ---
    if ordem is not None:
        for row in banco['outbox']:
            if row['contract_id'] != ordem['contract_id']:
                motivos.append('outbox_com_contrato_estranho')
                break
    elif banco['outbox']:
        motivos.append('outbox_com_contrato_estranho')

    # --- identidade: account_ref da intent == ref do pin do --pre ---
    if pin is not None and liquidadas:
        esperado = account_ref_esperado(pin)
        escopo = liquidadas[0]['scope']
        if type(escopo) is not str \
                or escopo != esperado + ':' + _escopo_ns(symbol) + ':' \
                + symbol:
            motivos.append('conta_despacho_diverge_do_pin')

    # --- ciclo aprovado: cycle_id REAL da linha dispatch_validated ---
    sinal = banco['sinais'].get(dec['signal_id']) if dec is not None else None
    if dec is not None and sinal is None:
        motivos.append('sinal_da_decisao_ausente')
    clog = _linhas_jsonl(Path(work_root) / 'cycle-log.jsonl')
    ciclo_id = _verifica_ciclo(work_root, clog, dec, sinal, symbol, motivos)
    # --- votos dos 11 papeis na MESMA cycle_id ---
    if ciclo_id is not None:
        _verifica_votos(Path(work_root), ciclo_id, motivos,
                        symbol=symbol)
    elif 'cycle_id_sem_votos' not in motivos:
        motivos.append('cycle_id_sem_votos')

    # --- evidencia: resultado + P&L com conta=DEMO, cruzada com o banco ---
    work_root = Path(work_root)
    cid = ordem['contract_id'] if ordem is not None else None
    lucro = None
    evs = sorted((work_root / 'evidence').glob('evidence-*.json')) \
        if (work_root / 'evidence').is_dir() else []
    if not evs:
        motivos.append('evidencia_ausente')
    else:
        try:
            ev = json.loads(evs[-1].read_text(encoding='utf-8'))
        except (OSError, ValueError):
            ev = None
        if type(ev) is not dict:
            motivos.append('evidencia_ilegivel')
        else:
            if ev.get('conta') != 'DEMO':
                motivos.append('evidencia_conta_nao_demo')
            if ev.get('result') not in RESULTADOS:
                motivos.append('evidencia_sem_resultado')
            lucro = _decimal(ev.get('profit'))
            if lucro is None:
                motivos.append('evidencia_sem_pnl')
            if cid is not None and ev.get('contract_id') != cid:
                motivos.append('evidencia_contract_id_diverge')
            if not (type(ev.get('profit_table')) is dict and ev['profit_table']):
                motivos.append('evidencia_sem_profit_table')
            if dec is not None:
                if ev.get('decision_numeric_id') != dec['id']:
                    motivos.append('evidencia_decisao_diverge')
                if ev.get('direction') != dec['direction']:
                    motivos.append('evidencia_direcao_diverge')
            if sinal is not None and ev.get('symbol') != sinal['symbol']:
                motivos.append('evidencia_simbolo_diverge')
            if lucro is not None and ev.get('result') in RESULTADOS:
                if (ev['result'] == 'win' and lucro <= 0) \
                        or (ev['result'] == 'loss' and lucro >= 0) \
                        or (ev['result'] == 'neutral' and lucro != 0):
                    motivos.append('resultado_incoerente_com_pnl')
            if cid is not None and len(liquidadas) == 1:
                alvo = _decimal(liquidadas[0]['settle_profit'])
                if lucro is not None and alvo is not None and lucro != alvo:
                    motivos.append('pnl_evidencia_diverge_da_intent')
    # --- espelho ops op:<cid> com a MESMA conta/resultado/P&L ---
    if cid is not None:
        extra = None if symbol in _FOREX_SYMBOLS else frozenset((symbol,))
        try:
            espelho = load_operation(work_root / 'ops', conta='DEMO',
                                     operation_id='op:' + str(cid),
                                     extra_symbols=extra)
            if espelho is None and (work_root / 'ops' / '_dias').is_dir():
                # v22x37q: layout particionado por dia (universo 25).
                from engine.storage.forex_operation_store import OperationStore
                _loja = OperationStore(work_root / 'ops')
                _loja.abrir()
                espelho = _loja.load(conta='DEMO', operation_id='op:' + str(cid),
                                     extra_symbols=extra)
        except Exception:
            espelho = None
        if type(espelho) is not dict:
            motivos.append('espelho_ops_ausente')
        else:
            if espelho.get('conta') != 'DEMO':
                motivos.append('espelho_conta_nao_demo')
            if espelho.get('result') not in RESULTADOS:
                motivos.append('espelho_sem_resultado')
            if _decimal(espelho.get('profit')) is None:
                motivos.append('espelho_sem_pnl')
            elif lucro is not None and _decimal(espelho.get('profit')) != lucro:
                motivos.append('pnl_espelho_diverge_da_evidencia')

    return ('settled' if not motivos else 'failed'), motivos


def _verifica_dry(work_root, db_path, saida, st, *, symbol, pin):
    """t1c (decisão registrada): ensaio DRY-dispatch — fluxo real ate o
    dispatch_validated, ZERO ordens, reserva resolvida sem compra."""
    motivos = []
    # v22x16 (decisão registrada): halt_sistema = parada limpa pela
    # sentinela; mesmo tratamento INCONCLUSIVO do stopped_by_owner.
    if st in STATUS_INCONCLUSIVO or st in ('stopped_by_owner', 'halt_sistema'):
        # t1d : sem sinal/teto NUNCA e falha de software —
        # INCONCLUSIVO auditado (0 ordens, 0 decisoes aprovadas, 0
        # intents nao terminais, outbox vazio). Intent RESERVADO ou
        # pendencia SEGUE falhando (nunca ignorado).
        banco = _audita_banco(db_path, motivos)
        if banco is None:
            return 'failed', motivos
        _audita_vazio(banco, motivos)
        if saida.get('orders_sent') not in (0, None):
            motivos.append('inconclusivo_com_orders_sent')
        if motivos:
            return 'failed', motivos
        return 'inconclusive', motivos
    if st != 'dry_dispatch_validated':
        return 'failed', ['status_dry_inesperado']
    if saida.get('orders_sent') not in (0, None):
        motivos.append('dry_com_orders_sent')
    banco = _audita_banco(db_path, motivos)
    if banco is None:
        return 'failed', motivos
    # Layout v22x37zz28t (troca de par com voto proprio): a borda vota
    # TODOS os pares da fila. Contrato dry (decisão registrada 13:31:22):
    # exatamente 1 aprovada por par da fila, nenhum par repetido, total
    # <= tamanho da fila, todo cycle_id aprovado com votos, 0 BUY.
    # Sombras 3B (medicao com 'sombra' nos motivos, stake 0) NAO sao
    # entrada: ficam fora da contagem.
    clog = _linhas_jsonl(Path(work_root) / 'cycle-log.jsonl')
    coletas = [l for l in clog or []
               if type(l) is dict
               and l.get('gate_reason') == 'collect_window'
               and type(l.get('symbol')) is str
               and type(l.get('cycle_id')) is str]
    fila_linhas = [l for l in clog or []
                   if type(l) is dict
                   and l.get('gate_reason') == 'fila_borda']
    fila_n = (fila_linhas[-1].get('fila_n') if fila_linhas else None)
    aprovadas = banco['aprovadas']
    # Sombra 3B so sai da conta se for medicao PURA: stake==0 E sem
    # order_intent/contrato ligado (decisão registrada 13:36:21); sombra
    # com intent ou stake>0 fica na conta E reprova ('sombra_com_ordem').
    reais = []
    for d in aprovadas:
        if 'sombra' in str(d['reasons'] or ''):
            pura = float(d['stake'] or 0) == 0.0 \
                and not any(it['decision_id'] == d['id']
                            for it in banco['intents']) \
                and not any(o['decision_id'] == d['id']
                            for o in banco['ordens'])
            if pura:
                continue
            motivos.append('sombra_com_ordem')
        reais.append(d)
    decs = []
    pares_vistos = set()
    for d in reais:
        if float(d['stake']) != float(STAKE_ESPERADO):
            motivos.append('stake_decisao_diferente_de_1')
        if d['duration_s'] != DURACAO_ESPERADA_S:
            motivos.append('duracao_diferente_de_900')
        if d['conta'] != 'DEMO':
            motivos.append('decisao_conta_nao_demo')
        sinal_d = banco['sinais'].get(d['signal_id'])
        if sinal_d is None:
            motivos.append('sinal_da_decisao_ausente')
            continue
        par_d = sinal_d['symbol']
        if par_d in pares_vistos:
            motivos.append('par_repetido_aprovado')
        pares_vistos.add(par_d)
        decs.append((d, sinal_d, par_d))
    if not coletas:
        # Fallback legado (fixtures sem collect_window): volta ao contrato
        # ANTIGO - exatamente 1 aprovada (decisão registrada 13:36:21).
        if len(reais) != 1:
            motivos.append('decisoes_aprovadas_diferente_de_1')
    else:
        if not reais:
            motivos.append('sem_decisao_aprovada')
        fila_pares = {l['symbol'] for l in coletas}
        for _, _, par_d in decs:
            if par_d not in fila_pares:
                motivos.append('par_aprovado_fora_da_fila')
        if type(fila_n) is int and not isinstance(fila_n, bool) \
                and len(decs) > fila_n:
            motivos.append('aprovadas_acima_da_fila')
    # A decisao DESPACHADA e a do par da linha dispatch_validated.
    disp_linhas = [l for l in clog or []
                   if type(l) is dict and l.get('approved') is True
                   and l.get('gate_reason') == 'dispatch_validated']
    pares_disp = [l.get('symbol') for l in disp_linhas]
    if len(disp_linhas) == 1:
        par_disp = pares_disp[0]
    elif len(disp_linhas) > 1 and symbol in pares_disp:
        # Item 8 (#237): N pares na borda, 1 dispatch_validated por par.
        par_disp = symbol
    else:
        par_disp = None
    if len(set(pares_disp)) != len(pares_disp):
        # duplicata no MESMO par reprova sempre.
        motivos.append('dispatch_validated_multiplo')
    dec = None
    sinal = None
    for d, sinal_d, par_d in decs:
        if par_disp is not None and par_d == par_disp:
            dec, sinal = d, sinal_d
    if dec is None and decs:
        dec, sinal = decs[0][0], decs[0][1]
    if banco['ordens']:
        motivos.append('dry_com_ordem')
    intents = banco['intents']
    # Item 8 (#237): N = pares DISTINTOS despachados na borda, 1 intent
    # por par (zero ordem em dry). Duplicata no MESMO par nao conta.
    n_disp = len(set(pares_disp)) if disp_linhas else 1
    if len(intents) != n_disp:
        motivos.append('dry_intents_diferente_de_1')
    else:
        par_por_decisao = {d_['id']: p_ for d_, _s, p_ in decs}
        decisoes_vistas = set()
        for it in intents:
            if it['state'] != 'resolved_no_buy' \
                    or it['contract_id'] is not None:
                motivos.append('dry_intent_nao_resolvida')
            if n_disp == 1:
                if dec is not None and it['decision_id'] != dec['id']:
                    motivos.append('intent_nao_ligada_a_decisao')
                par_it = symbol
            else:
                par_it = par_por_decisao.get(it['decision_id'])
                if (par_it is None or par_it not in pares_disp
                        or it['decision_id'] in decisoes_vistas):
                    motivos.append('intent_nao_ligada_a_decisao')
                decisoes_vistas.add(it['decision_id'])
            if pin is not None and par_it is not None:
                esperado = account_ref_esperado(pin)
                escopo = it['scope']
                if type(escopo) is not str \
                        or escopo != esperado + ':' + _escopo_ns(par_it) \
                        + ':' + par_it:
                    motivos.append('conta_despacho_diverge_do_pin')
    if banco['outbox']:
        motivos.append('outbox_com_contrato_estranho')
    ciclo_id = _verifica_ciclo(work_root, clog, dec, sinal, symbol, motivos,
                               disp_par=(par_disp if len(disp_linhas) > 1
                                         else None))
    ciclos_vistos = set()
    if ciclo_id is not None:
        ciclos_vistos.add(ciclo_id)
        if not _ramo_cego_sem_votos(work_root, clog, dec, ciclo_id):
            _verifica_votos(Path(work_root), ciclo_id, motivos,
                            symbol=symbol)
    elif 'cycle_id_sem_votos' not in motivos:
        motivos.append('cycle_id_sem_votos')
    # Todo par aprovado NAO despachado: a propria coleta dele na borda
    # (collect_window) tem que ter linha de votos — senao
    # 'cycle_id_sem_votos' (decisão registrada 13:31:22).
    for d, sinal_d, par_d in decs:
        if dec is not None and d['id'] == dec['id']:
            continue
        cand = None
        for l in coletas:
            if l['symbol'] != par_d:
                continue
            par = _parse_cycle_id(l['cycle_id'], par_d)
            if par is None:
                continue
            _, borda_c = par
            epoch_d = sinal_d['epoch']
            if type(epoch_d) is int and borda_c - 30 <= epoch_d < borda_c:
                cand = l['cycle_id']
        if cand is None:
            cand = [l['cycle_id'] for l in coletas
                    if l['symbol'] == par_d]
            cand = cand[0] if len(cand) == 1 else None
        if cand is None or cand in ciclos_vistos:
            motivos.append('cycle_id_sem_votos')
            continue
        ciclos_vistos.add(cand)
        _verifica_votos(Path(work_root), cand, motivos, symbol=par_d)
    # NENHUM artefato de ordem: evidencia e espelho sao proibidos no dry.
    work_root = Path(work_root)
    ev_dir = work_root / 'evidence'
    if ev_dir.is_dir() and list(ev_dir.glob('evidence-*.json')):
        motivos.append('dry_com_evidencia_de_ordem')
    ops_dir = work_root / 'ops'
    if ops_dir.is_dir() and any(ops_dir.rglob('*.json')):
        motivos.append('dry_com_espelho_de_ordem')
    return ('dry_ok' if not motivos else 'failed'), motivos


DRY_EVIDENCE_SCHEMA = 'ensaio1-dry-evidence/v1'


def _sha256_path(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for bloco in iter(lambda: f.read(1 << 20), b''):
            h.update(bloco)
    return h.hexdigest()


def _stdout_rel_ok(stdout_rel):
    return type(stdout_rel) is str and bool(stdout_rel) \
        and not stdout_rel.startswith('/') and '\\' not in stdout_rel \
        and '..' not in stdout_rel.split('/')


def _conta_votos_db(db_path):
    try:
        conn = sqlite3.connect('file:%s?mode=ro' % Path(db_path), uri=True)
        try:
            return int(conn.execute(
                'SELECT COUNT(*) FROM votes').fetchone()[0])
        finally:
            conn.close()
    except (sqlite3.Error, TypeError, ValueError):
        return None


def emite_dry_evidence(out_path, *, pin, code_hash, trial_id, zip_path,
                       stdout_rel=None, symbol=None,
                       resultado_trial='dry_ok', db_path=None):
    """t1d : manifesto da evidencia dry ACEITA, escrito ao fim
    da etapa Dry. A conta vira account_ref derivado (HMAC estavel,
    nunca o pin em arquivo). t1e (registro:26 item 1): stdout_rel
    (caminho do log DENTRO do trial) e symbol ficam no manifesto para
    a validacao reexecutar o post-dry nos artefatos do zip."""
    motivos = []
    if type(code_hash) is not str \
            or re.fullmatch(r'[0-9a-f]{40}', code_hash) is None:
        motivos.append('code_hash_invalido')
    if type(trial_id) is not str or not trial_id:
        motivos.append('trial_id_invalido')
    if not _stdout_rel_ok(stdout_rel):
        motivos.append('stdout_rel_invalido')
    votos = None
    if resultado_trial not in ('dry_ok', 'no_signal_documented'):
        motivos.append('resultado_trial_invalido')
    elif resultado_trial == 'no_signal_documented':
        votos = _conta_votos_db(db_path) if db_path else None
        if type(votos) is not int or votos <= 0:
            motivos.append('sem_sinal_sem_votos_gravados')
    try:
        sha = _sha256_path(zip_path)
    except OSError:
        motivos.append('zip_ausente')
        sha = None
    if motivos:
        return 'failed', motivos
    sem_sinal = resultado_trial == 'no_signal_documented'
    man = dict(schema=DRY_EVIDENCE_SCHEMA,
               status='dry_no_signal_ok' if sem_sinal else 'dry_ok',
               checker_rc=2 if sem_sinal else 0,
               code_hash=code_hash, account_ref=account_ref_esperado(pin),
               trial_id=trial_id, zip_name=os.path.basename(zip_path),
               zip_sha256=sha, stdout_rel=stdout_rel,
               created=int(time.time()))
    if sem_sinal:
        man['trial_status'] = 'no_signal_documented'
        man['votos_gravados'] = votos
    if type(symbol) is str and symbol:
        man['symbol'] = symbol
    tmp = out_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(man, f, indent=1, sort_keys=True)
        f.write('\n')
    os.replace(tmp, out_path)
    return 'dry_evidence_emitida', []


def _reexecuta_post_dry(zip_path, man, pin, *, sem_sinal=False):
    """t1e (registro:26 item 1): reabre o ZIP com guard e REEXECUTA
    o post-dry nos artefatos extraidos; nunca confia no status
    autodeclarado. Amarra trial/commit/conta/cycle_id via verifica_post
    com pin (account_ref) e o trial/commit ja conferidos no manifesto."""
    trial = man.get('trial_id')
    stdout_rel = man.get('stdout_rel')
    if not _stdout_rel_ok(stdout_rel):
        return False, ['evidencia_sem_stdout_rel']
    symbol = man.get('symbol')
    if type(symbol) is not str or not symbol:
        symbol = 'R_100'
    try:
        zf = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile):
        return False, ['evidencia_zip_invalido']
    alvo = None
    try:
        with zf:
            prefixo = trial + '/'
            alvo = tempfile.mkdtemp(prefix='dryev-')
            encontrou = False
            vistos = set()
            for info in zf.infolist():
                if info.is_dir():
                    continue
                # t1f (Driver 03:55): Compress-Archive (Windows) grava
                # separador '\\' - normaliza para '/' ANTES dos guards;
                # seguem rejeitados '..', raiz, drive letter, absoluto e
                # UNC apos normalizar. Extracao manual pelo nome
                # normalizado (extractall gravaria o nome cru).
                nome = info.filename.replace('\\', '/')
                if (nome.startswith('/') or re.match(r'^[A-Za-z]:', nome)
                        or '..' in nome.split('/')):
                    return False, ['evidencia_zip_caminho']
                if nome in vistos:
                    # registro: duplicata APOS normalizar (zip-slip).
                    return False, ['evidencia_zip_duplicata']
                vistos.add(nome)
                if not nome.startswith(prefixo):
                    continue
                destino = os.path.join(alvo, nome)
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                with zf.open(info) as src, open(destino, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
                encontrou = True
            if not encontrou:
                return False, ['evidencia_trial_ausente']
        base = Path(alvo) / trial
        try:
            status2, motivos2 = verifica_post(
                base / 'work', base / 'run.sqlite', base / stdout_rel,
                symbol=symbol, pin=pin, dry=True)
        except Exception:
            return False, ['evidencia_reexecucao:excecao']
        esperado = 'inconclusive' if sem_sinal else 'dry_ok'
        if status2 != esperado:
            return False, ['evidencia_reexecucao:' + ','.join(motivos2)]
        if sem_sinal:
            votos = _conta_votos_db(base / 'run.sqlite')
            if type(votos) is not int or votos <= 0 \
                    or votos != man.get('votos_gravados'):
                return False, ['evidencia_sem_sinal_sem_votos']
        return True, []
    finally:
        if alvo is not None:
            shutil.rmtree(alvo, ignore_errors=True)


def valida_dry_evidence(evidence_path, *, pin, code_hash, symbol='R_100'):
    """t1d : o BUY so roda com evidencia dry ACEITA e INTEGRA —
    manifesto dry_ok + MESMO commit (code-hash) + MESMA conta (ref
    derivado do pin) + zip com sha256 exato. Ciclo NOVO por construcao
    (trial novo no controlador); aqui o trial_id precisa existir.
    t1e (registro:26 item 1): o ZIP e reaberto com guard e o
    post-dry e REEXECUTADO nos artefatos (status autodeclarado nao
    basta); manifesto exige stdout_rel."""
    motivos = []
    try:
        with open(evidence_path, encoding='utf-8') as f:
            man = json.load(f)
    except (OSError, ValueError):
        return 'failed', ['evidencia_ausente']
    if type(man) is not dict:
        return 'failed', ['evidencia_ilegivel']
    if man.get('schema') != DRY_EVIDENCE_SCHEMA:
        motivos.append('evidencia_esquema')
    sem_sinal = man.get('status') == 'dry_no_signal_ok'
    if sem_sinal:
        if man.get('checker_rc') != 2 \
                or man.get('trial_status') != 'no_signal_documented' \
                or type(man.get('votos_gravados')) is not int \
                or man.get('votos_gravados') <= 0:
            motivos.append('dry_ok_falso')
    elif man.get('status') != 'dry_ok' or man.get('checker_rc') != 0:
        motivos.append('dry_ok_falso')
    if man.get('code_hash') != code_hash:
        motivos.append('evidencia_de_outro_commit')
    if man.get('account_ref') != account_ref_esperado(pin):
        motivos.append('evidencia_de_outro_pin')
    # t2b (Driver; decisão registrada): o simbolo/dominio do manifesto amarra
    # o BUY ao MESMO simbolo validado; legado SEM simbolo so vale para o
    # default R_100, nunca forex por inferencia.
    man_symbol = man.get('symbol')
    if type(man_symbol) is not str or not man_symbol:
        if symbol != 'R_100':
            motivos.append('evidencia_sem_simbolo')
    elif man_symbol != symbol or _escopo_ns(man_symbol) != _escopo_ns(
            symbol) or (man_symbol != 'R_100'
                        and man_symbol not in _FOREX_CHECKER):
        motivos.append('evidencia_de_outro_simbolo')
    if type(man.get('trial_id')) is not str or not man.get('trial_id'):
        motivos.append('evidencia_sem_trial')
    zip_name = man.get('zip_name')
    if type(zip_name) is not str or os.path.basename(zip_name) != zip_name:
        motivos.append('evidencia_zip_nome')
        zip_name = None
    esperado = man.get('zip_sha256')
    if type(esperado) is not str \
            or re.fullmatch(r'[0-9a-f]{64}', esperado) is None:
        motivos.append('evidencia_sem_sha')
        esperado = None
    zip_path = None
    if zip_name is not None and esperado is not None:
        zip_path = os.path.join(
            os.path.dirname(os.path.abspath(evidence_path)), zip_name)
        try:
            real = _sha256_path(zip_path)
        except OSError:
            motivos.append('zip_ausente')
        else:
            if real != esperado:
                motivos.append('evidencia_adulterada')
    if not motivos and zip_path is not None:
        ok2, motivos2 = _reexecuta_post_dry(
            zip_path, man, pin, sem_sinal=sem_sinal)
        if not ok2:
            motivos.extend(motivos2)
    return ('dry_evidence_ok' if not motivos else 'failed'), motivos


def resolve_symbol(work_root):
    """Simbolo REALMENTE operado na rodada, lido das linhas
    dispatch_validated do cycle-log (nunca hardcode nem inferencia).
    O universo forex completo despacha N pares DISTINTOS na mesma
    borda (1 dispatch_validated por par, como o _verifica_dry ja
    audita): o simbolo resolvido e o do PRIMEIRO despacho, e o
    checker --post --dry segue auditando todos os pares, decisoes,
    intents e votos. Duplicata no MESMO par, zero linhas, symbol
    ausente ou desconhecido = failed (fail-closed)."""
    clog = _linhas_jsonl(Path(work_root) / 'cycle-log.jsonl')
    if clog is None:
        return 'failed', ['cycle_log_ilegivel']
    disp = [l for l in clog
            if type(l) is dict and l.get('approved') is True
            and l.get('gate_reason') == 'dispatch_validated']
    if not disp:
        return 'failed', ['dispatch_validated_ausente']
    symbols = [l.get('symbol') for l in disp]
    if any(type(s) is not str or not s for s in symbols):
        return 'failed', ['dispatch_sem_simbolo']
    if any(s != 'R_100' and s not in _FOREX_CHECKER for s in symbols):
        return 'failed', ['dispatch_simbolo_desconhecido']
    if len(set(symbols)) != len(symbols):
        return 'failed', ['dispatch_validated_multiplo']
    return 'symbol_ok', [symbols[0]]


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument('--pre', action='store_true')
    p.add_argument('--post', action='store_true')
    p.add_argument('--audit-empty', action='store_true')
    p.add_argument('--emite-dry-evidence', action='store_true')
    p.add_argument('--valida-dry-evidence', action='store_true')
    p.add_argument('--resolve-symbol', action='store_true')
    p.add_argument('--dry', action='store_true')
    p.add_argument('--service')
    p.add_argument('--evidence')
    p.add_argument('--code-hash')
    p.add_argument('--trial-id')
    p.add_argument('--zip-path')
    p.add_argument('--stdout-rel')
    p.add_argument('--out')
    p.add_argument('--username')
    p.add_argument('--pin')
    p.add_argument('--work-root')
    p.add_argument('--db-path')
    p.add_argument('--stdout-json')
    p.add_argument('--symbol', default='R_100')
    p.add_argument('--resultado-trial', default='dry_ok',
                   choices=('dry_ok', 'no_signal_documented'))
    p.add_argument('--runner', default=str(Path(__file__).resolve()))
    args = p.parse_args(argv)
    if (args.pre, args.post, args.audit_empty, args.emite_dry_evidence,
            args.valida_dry_evidence, args.resolve_symbol).count(True) != 1:
        return _emit('failed', motivos=['escolha_exatamente_um_modo'])
    if args.resolve_symbol:
        if not args.work_root:
            return _emit('failed', motivos=['resolve_sem_caminhos'])
        status, det = resolve_symbol(args.work_root)
        if status == 'symbol_ok':
            return _emit('symbol_ok', symbol=det[0])
        return _emit('failed', motivos=det)
    if args.emite_dry_evidence:
        if not (args.pin and args.code_hash and args.trial_id
                and args.zip_path and args.out):
            return _emit('failed', motivos=['evidencia_sem_caminhos'])
        status, motivos = emite_dry_evidence(
            args.out, pin=args.pin, code_hash=args.code_hash,
            trial_id=args.trial_id, zip_path=args.zip_path,
            stdout_rel=args.stdout_rel, symbol=args.symbol,
            resultado_trial=args.resultado_trial, db_path=args.db_path)
        return _emit(status, motivos=motivos)
    if args.valida_dry_evidence:
        if not (args.evidence and args.pin and args.code_hash):
            return _emit('failed', motivos=['evidencia_sem_caminhos'])
        status, motivos = valida_dry_evidence(
            args.evidence, pin=args.pin, code_hash=args.code_hash,
            symbol=args.symbol)
        return _emit(status, motivos=motivos)
    if args.audit_empty:
        if not args.db_path:
            return _emit('failed', motivos=['audit_sem_caminhos'])
        motivos = []
        banco = _audita_banco(args.db_path, motivos)
        if banco is not None:
            _audita_vazio(banco, motivos)
        return _emit('audit_empty_ok' if banco is not None and not motivos
                     else 'failed', motivos=motivos)
    if args.pre:
        if not (args.service and args.username and args.pin):
            return _emit('failed', motivos=['pre_sem_credenciais'])
        from scripts.aceite_1_live_demo import _real_session_factory

        class _Args:
            service, username, pin = args.service, args.username, args.pin
            synthetic_r100 = True

        ok, motivos = asyncio.run(verifica_pre(
            args.pin, runner_path=args.runner,
            session_factory=lambda: _real_session_factory(_Args)))
        return _emit('pre_ok' if ok else 'failed', motivos=motivos)
    if not (args.work_root and args.db_path and args.stdout_json):
        return _emit('failed', motivos=['post_sem_caminhos'])
    status, motivos = verifica_post(args.work_root, args.db_path,
                                    args.stdout_json, symbol=args.symbol,
                                    pin=args.pin, dry=args.dry)
    if status == 'inconclusive':
        # Issue 631: o controlador so classifica SEM_SINAL_NA_JANELA
        # (evidencia aceita) com votos gravados provados; sem votos
        # (janela fechada) segue inconclusivo para reagendar, nunca
        # reprova na emissao. Contagem ilegivel = None (fail-closed:
        # nao prova voto nenhum).
        return _emit(status, motivos=motivos,
                     votos_gravados=_conta_votos_db(args.db_path))
    return _emit(status, motivos=motivos)


if __name__ == '__main__':
    sys.exit(main())
