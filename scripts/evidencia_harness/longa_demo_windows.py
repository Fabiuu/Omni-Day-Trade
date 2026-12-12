"""Roteiro Windows da DEMO longa portatil (decisao registrada do dono):
duas partes de 210 min na grade M15, em cadeia (B comeca onde A termina),
checkpoint hash-encadeado por parte e RESUMO UNICO por parte (trades,
acertos, RAM/CPU pico, reconexoes) em resumo-longa.json sob o work_root.

Sem BUY fora da entrada DEMO-only: o spawn concreto chama
scripts/longa_demo_portatil.py (que recusa REAL na inicializacao); este
roteiro orquestra janela, mercado aberto, checkpoint, resumo e aborto
fail-closed. A janela inteira (420 min) precisa cair em mercado forex
aberto (mesma regra GMT do ranking: seg-qui integral, sexta ate 20:55,
sab/dom e feriados fechados); NUNCA se troca M15 forex por sintetico.
"""
import argparse
import json
import math
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path

from engine.data.forex_pair_ranking import janela_bloqueada
from scripts.evidencia_harness.segmento_demo_windows import (
    checkpoint, janela, le_totais)

PARTE_MINUTOS = 210
PARTES = ('A', 'B')
RESUMO_NOME = 'resumo-longa.json'
CAMPOS_METRICA = ('ram_pico_mb', 'cpu_pico_pct', 'reconexoes')
_AMOSTRA_S = 30


class ParteFalhou(RuntimeError):
    """Spawn da parte retornou saida diferente de zero: aborta a cadeia."""


def mercado_aberto_suficiente(inicio_epoch, fim_epoch, *,
                              bloqueada=janela_bloqueada):
    """True se TODO instante M15 da janela cai em mercado forex aberto.

    Fail-closed (diferente da sonda read-only, que e fail-open): qualquer
    amostra bloqueada (fim de semana, sexta apos 20:55 GMT, feriado)
    recusa a janela inteira."""
    e = inicio_epoch
    while e < fim_epoch:
        if bloqueada(e, tm_gmt=time.gmtime(e)):
            return False
        e += 900
    return True


def trades_acertos(db):
    """(trades, acertos) acumulados do DB (mode=ro): trades = intents
    settled; acertos = settled com settle_profit numerico > 0. Profit
    ilegivel = fail-closed (ValueError)."""
    with closing(sqlite3.connect(db.resolve().as_uri() + '?mode=ro',
                                 uri=True)) as conn:
        if conn.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError('sqlite_inconsistente')
        rows = conn.execute("SELECT settle_profit FROM order_intents"
                            " WHERE state='settled'").fetchall()
    acertos = 0
    for (p,) in rows:
        if p is None:
            continue
        try:
            lucro = Decimal(str(p))
        except InvalidOperation:
            raise ValueError('profit_ilegivel') from None
        if lucro > 0:
            acertos += 1
    return len(rows), acertos


def _metricas_limpas(bruto):
    """Allowlist fechada de metricas numericas >= 0. Chaves fora da lista
    NUNCA entram no arquivo (nada de token/caminho vazando via amostrador);
    valor invalido em chave conhecida = fail-closed."""
    if bruto is None:
        return {}
    if type(bruto) is not dict:
        raise ValueError('amostra_invalida')
    out = {}
    for k in CAMPOS_METRICA:
        v = bruto.get(k)
        if v is None:
            continue
        if (type(v) not in (int, float) or isinstance(v, bool)
                or not math.isfinite(v) or v < 0):
            raise ValueError('amostra_invalida')
        out[k] = v
    return out


def grava_resumo(path, entrada):
    """Arquivo UNICO da longa: uma entrada por parte; regravar a mesma
    parte SUBSTITUI (nunca duplica). Escrita atomica (tmp + replace).
    Retorna o sha256 do arquivo final."""
    path = Path(path)
    if path.exists():
        try:
            obj = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError('resumo_invalido') from None
        if type(obj) is not dict or type(obj.get('partes')) is not list:
            raise ValueError('resumo_invalido')
    else:
        obj = {'schema': 1, 'partes': []}
    obj['partes'] = [p for p in obj['partes']
                     if type(p) is dict and p.get('parte') != entrada['parte']]
    obj['partes'].append(entrada)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.resumo-',
                               suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(obj, fh, ensure_ascii=False, sort_keys=True)
            fh.write('\n')
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _reconexoes_token_probe(work_root):
    """Reconexoes da sessao privada no episodio: linhas 'reconectado' do
    token-probe.jsonl do work_root (mesma fonte que o runner grava por
    reconexao). Arquivo ausente = 0."""
    p = Path(work_root) / 'token-probe.jsonl'
    if not p.is_file():
        return 0
    n = 0
    with p.open(encoding='utf-8', errors='replace') as fh:
        for linha in fh:
            try:
                if json.loads(linha).get('status') == 'reconectado':
                    n += 1
            except json.JSONDecodeError:
                continue
    return n


def _mem_cpu_linux(pid):
    with open('/proc/%d/statm' % pid) as fh:
        residente = int(fh.read().split()[1])
    ram_mb = residente * (os.sysconf('SC_PAGE_SIZE') / 1048576)
    with open('/proc/%d/stat' % pid) as fh:
        partes = fh.read().rsplit(')', 1)[1].split()
    jiffies = int(partes[11]) + int(partes[12])
    cpu_s = jiffies / os.sysconf('SC_CLK_TCK')
    return ram_mb, cpu_s


def _mem_cpu_windows(pid, handle):
    import ctypes
    from ctypes import wintypes

    class _FT(ctypes.Structure):
        _fields_ = [('a', wintypes.DWORD), ('b', wintypes.DWORD)]

    class _PMC(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('a', wintypes.DWORD) * 9,
                    ('PeakWorkingSetSize', ctypes.c_size_t),
                    ('resto', ctypes.c_size_t) * 5]

    k32 = ctypes.windll.kernel32
    pmc = _PMC()
    pmc.cb = ctypes.sizeof(_PMC)
    if not k32.GetProcessMemoryInfo(int(handle), ctypes.byref(pmc), pmc.cb):
        return None, None
    cri, sai, ker, usr = _FT(), _FT(), _FT(), _FT()
    if not k32.GetProcessTimes(int(handle), ctypes.byref(cri),
                               ctypes.byref(sai), ctypes.byref(ker),
                               ctypes.byref(usr)):
        return pmc.PeakWorkingSetSize / 1048576, None
    cemns = ((ker.b << 32 | ker.a) + (usr.b << 32 | usr.a))
    return pmc.PeakWorkingSetSize / 1048576, cemns / 1e7


def _mem_cpu(pid, handle=None):
    if sys.platform == 'win32':
        return _mem_cpu_windows(pid, handle)
    return _mem_cpu_linux(pid)


def spawn_padrao(*, runner_root, commit, work_root, db_path, service,
                 username, pin, llm_service, llm_username, stop_port,
                 python=sys.executable, dormir=time.sleep):
    """Spawn CONCRETO de uma parte: sobe a entrada DEMO-only como filho,
    amostra RAM/CPU pico a cada 30s ate o fim e conta reconexoes pelo
    token-probe.jsonl do work_root. Retorna (exit_code, metricas)."""
    def spawn(parte, fim_epoch):
        cmd = [python, str(Path(runner_root) / 'scripts'
                           / 'longa_demo_portatil.py'),
               '--runner-root', str(runner_root), '--runner-commit', commit,
               '--work-root', str(work_root), '--db-path', str(db_path),
               '--service', service, '--username', username, '--pin', pin,
               '--llm-service', llm_service, '--llm-username', llm_username,
               '--max-minutes', str(PARTE_MINUTOS),
               '--stop-port', str(stop_port)]
        proc = subprocess.Popen(cmd, cwd=str(runner_root))
        ram_pico = 0.0
        cpu0 = parede0 = None
        cpu_pico = 0.0
        while proc.poll() is None:
            try:
                ram, cpu = _mem_cpu(proc.pid, getattr(proc, '_handle', None))
            except (OSError, ValueError):
                ram, cpu = None, None
            if ram is not None:
                ram_pico = max(ram_pico, ram)
            agora = time.monotonic()
            if cpu is not None:
                if cpu0 is not None and agora > parede0:
                    uso = 100.0 * (cpu - cpu0) / (agora - parede0)
                    cpu_pico = max(cpu_pico, min(uso, 100.0 * os.cpu_count()))
                cpu0, parede0 = cpu, agora
            dormir(_AMOSTRA_S)
        return proc.returncode, {'ram_pico_mb': round(ram_pico, 1),
                                 'cpu_pico_pct': round(cpu_pico, 1),
                                 'reconexoes': _reconexoes_token_probe(work_root)}
    return spawn


def roda_longa(*, janela_inicio, spawn, agora, work_root, db_path, build,
               exe_sha256, amostrador=None):
    """Roda as partes A e B em cadeia. Retorna evidencia com checkpoints.

    Fail-closed: janela fora da grade/limites (janela()), mercado fechado
    em qualquer M15 da janela (mercado_aberto_suficiente), saida != 0 de
    qualquer parte (ParteFalhou, sem chamar a proxima), intent nao
    terminal (le_totais) ou profit ilegivel (trades_acertos). O resumo da
    parte ja gravada PERMANECE se a parte seguinte falhar.
    O spawn devolve exit_code ou (exit_code, metricas); o amostrador
    injetado (testes) sobrepoe as metricas do spawn quando informado.
    """
    work_root = Path(work_root)
    db_path = Path(db_path)
    inicio, fim = janela(janela_inicio, PARTE_MINUTOS, agora)
    if not mercado_aberto_suficiente(inicio, inicio
                                     + 2 * PARTE_MINUTOS * 60):
        raise ValueError('janela_mercado_fechado')
    hashes = {}
    trades_prev = acertos_prev = rnb_prev = 0
    for parte in PARTES:
        r = spawn(parte, fim)
        metricas = None
        if type(r) is tuple:
            r, metricas = r
        if amostrador is not None:
            metricas = amostrador(parte)
        if r != 0:
            raise ParteFalhou('parte_%s_falhou' % parte)
        totais = le_totais(db_path)
        hashes['checkpoint_' + parte] = checkpoint(
            work_root / ('checkpoint-%s.json' % parte), build=build,
            exe=exe_sha256, inicio=inicio, fim=fim, parte=parte,
            totais=totais)
        trades_ac, acertos_ac = trades_acertos(db_path)
        entrada = {'parte': parte, 'inicio_utc': inicio, 'fim_utc': fim,
                   'trades': trades_ac - trades_prev,
                   'acertos': acertos_ac - acertos_prev,
                   'resolved_no_buy': totais['resolved_no_buy'] - rnb_prev,
                   'metricas': _metricas_limpas(metricas),
                   'checkpoint': hashes['checkpoint_' + parte]}
        hashes['resumo_sha256'] = grava_resumo(work_root / RESUMO_NOME,
                                               entrada)
        trades_prev, acertos_prev = trades_ac, acertos_ac
        rnb_prev = totais['resolved_no_buy']
        inicio, fim = fim, fim + PARTE_MINUTOS * 60
    return {'partes': list(PARTES), 'totais': totais, **hashes}


def monta_parser():
    p = argparse.ArgumentParser(
        prog='longa_demo_windows',
        description='Roteiro da DEMO longa portatil (2 x 210 min, M15, '
                    'DEMO-only, fail-closed)')
    p.add_argument('--janela', required=True,
                   help='inicio ISO UTC da parte A (grade M15)')
    p.add_argument('--runner-root', required=True)
    p.add_argument('--runner-commit', required=True)
    p.add_argument('--work-root', required=True)
    p.add_argument('--db-path', required=True)
    p.add_argument('--service', required=True)
    p.add_argument('--username', required=True)
    p.add_argument('--pin', required=True)
    p.add_argument('--llm-service', default='')
    p.add_argument('--llm-username', default='')
    p.add_argument('--stop-port', type=int, required=True)
    p.add_argument('--build', required=True)
    p.add_argument('--exe-sha256', required=True)
    return p


def main(argv=None, *, spawn=None, amostrador=None, agora=None):
    """CLI do roteiro. Codigos: 0 = longa concluida; 1 = qualquer recusa
    ou falha (mensagem curta em stderr, sem segredo)."""
    args = monta_parser().parse_args(argv)
    if spawn is None:
        spawn = spawn_padrao(
            runner_root=args.runner_root, commit=args.runner_commit,
            work_root=args.work_root, db_path=args.db_path,
            service=args.service, username=args.username, pin=args.pin,
            llm_service=args.llm_service, llm_username=args.llm_username,
            stop_port=args.stop_port)
    try:
        ev = roda_longa(janela_inicio=args.janela, spawn=spawn,
                        agora=time.time() if agora is None else agora,
                        work_root=args.work_root, db_path=args.db_path,
                        build=args.build, exe_sha256=args.exe_sha256,
                        amostrador=amostrador)
    except ParteFalhou as exc:
        print('decisao=abortar motivo=' + str(exc), file=sys.stderr)
        return 1
    except (ValueError, OSError) as exc:
        print('decisao=abortar motivo=' + type(exc).__name__ + ':'
              + str(exc), file=sys.stderr)
        return 1
    print('decisao=concluida partes=' + ','.join(ev['partes'])
          + ' resumo_sha256=' + ev['resumo_sha256'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
