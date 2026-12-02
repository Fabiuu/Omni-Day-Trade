"""Watchdog com relaunch automatico do runner (v22w, decisão registrada).

O runner NAO pode morrer e ficar parado: ao cair (exit recuperavel),
o watchdog relanca o MESMO comando, com limite de taxa para nao entrar
em loop (max N relancamentos por janela; esgotado = para com codigo 3
e exige revisao, mesma filosofia fail-closed do supervisor). Cada
queda vira uma entrada JSONL no log do watchdog com codigo de saida,
duracao e o traceback estruturado do cycle-log do runner (campo
'traceback' gravado pelo fatal_error desde a v22w), quando presente.

STOP SAGRADO (v22w2, Driver 00:06, decisão registrada): o STOP/PARAR TUDO
vence SEMPRE - checado ANTES de CADA launch (inclusive o primeiro) e
logo depois de CADA sleep de backoff; um STOP durante o backoff NUNCA
relanca. O STOP e o arquivo em disco (--stop-file, mesmo arquivo que
o controlador escreve no PARAR TUDO): persiste em disco, sobrevive a
reboot e so sai por acao manual do dono (o watchdog JAMAIS cria,
move ou apaga o arquivo).

POLITICA DE RC (v22w2, Driver 00:07): relaunch SO para rc da
allowlist de crash recuperavel (1 erro generico, 6 feed persistente,
>=128 morte por sinal). Denylist de seguranca NUNCA relanca e escala
com rc 3 (revisao manual): 2 (config_invalid / startup_drain_failed),
3 (manual_review_unknown / manual_review_reconnect_diverged), 5
(stop_failed_manual_review) e qualquer rc DESCONHECIDO (fail-closed).
rc 4 (stopped_by_owner) sai limpo com 4 - STOP vence. rc 0 nunca
relanca.

RC 8 (v22x3, decisão registrada): no_signal_documented = fim de janela
AUDITADO sem sinal - benigno, NAO e falha de seguranca. O watchdog
registra window_end_no_signal e sai limpo com 8, sem relaunch e sem
escalacao: quem orquestra (supervisor/ensaio) pode abrir nova janela
auditada sem STOP. Isso tira no_signal_documented da denylist do
rc 2 sem liberar rc 2 generico (config_invalid/startup_drain_failed
seguem escalando).

GATE DE INTENT (Driver 23:46, endurecido v22w2 Driver 00:07): o
watchdog NUNCA toca no SQLite para escrever, nunca rearma intent e
nunca gera segundo BUY. Com --db-path, ANTES de cada relancamento ele
LE o SQLite: qualquer intent sentado em bought_unrecorded BLOQUEIA o
relancamento e escala com rc 3 - processo parado nunca duplica frame
nem ordem, e reservas expiram por frescor <2s. issue 70 fatia 2b
(criterio do dono): unknown/uncertain SAIRAM do gate - sao recibo
perdido sem achado, bloqueio SO do par (o launcher exclui o par do
universo; desbloqueio so por reconciliacao provada); bought_unrecorded
= dinheiro possivel e SEGUE barrando tudo.
A reconciliacao desses intents e feita por relancamento MANUAL apos
revisao (o drain de startup do proprio runner continua cuidando do
caminho auditado). Erro de leitura do DB = escala (fail-closed).

Uso:
  python scripts/runner_watchdog.py --log ops/watchdog.jsonl \
      --cycle-log <work_root>/cycle-log.jsonl -- <comando do runner>
"""
import argparse
import contextlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

# Allowlist de crash recuperavel (Driver 00:07); sinais (>=128) sao
# crash por natureza. Denylist: 2, 3, 5 e rc desconhecido = rc 3.
_RC_RELANCAVEL = frozenset({1, 6})
_RC_STOP_OWNER = 4
# v22x3 (decisão registrada): fim de janela auditado sem sinal (benigno).
_RC_NO_SIGNAL = 8
# issue 70 fatia 2b (criterio do dono): so bought_unrecorded barra o
# relaunch (dinheiro possivel). unknown/uncertain = bloqueio por par,
# tratado pelo launcher via --excluir-symbols.
_INTENTS_BLOQUEANTES = (
    'unknown', 'uncertain', 'bought_unrecorded')


def _tail_traceback(cycle_log):
    """Ultimo traceback estruturado do cycle-log do runner, ou None."""
    if not cycle_log:
        return None
    try:
        linhas = Path(cycle_log).read_text(encoding='utf-8').splitlines()
    except Exception:
        return None
    for linha in reversed(linhas[-50:]):
        try:
            rec = json.loads(linha)
        except (ValueError, TypeError):
            continue
        if type(rec) is dict and rec.get('traceback'):
            return rec['traceback']
    return None


def _intents_pendentes(db_path):
    """True se ha intent sentado em estado que exige revisao manual.

    Somente LEITURA (uri ro). DB ausente ou sem a tabela = sem intents
    (primeiro boot). Erro de leitura = True (fail-closed: sem prova de
    intents limpos, NAO relanca)."""
    if not db_path:
        return False
    p = Path(db_path)
    if not p.exists():
        return False
    try:
        # contextlib.closing: o 'with' do sqlite3 so faz commit/rollback
        # e NAO fecha o handle - no Windows o handle aberto trava a
        # limpeza do DB temporario com WinError 32 (Driver 00:22).
        with contextlib.closing(sqlite3.connect(
                'file:%s?mode=ro' % p, uri=True)) as c:
            tabelas = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if 'order_intents' not in tabelas:
                return False
            marks = ','.join('?' * len(_INTENTS_BLOQUEANTES))
            n = c.execute(
                'SELECT count(*) FROM order_intents WHERE state IN (%s)'
                % marks, _INTENTS_BLOQUEANTES).fetchone()[0]
        return n > 0
    except Exception:
        return True



def _hidden_spawn_kwargs():
    # decisão registrada (janela preta no host): CREATE_NO_WINDOW +
    # STARTF_USESHOWWINDOW no filho em Windows; fora, {}.
    if os.name != 'nt':
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return dict(creationflags=subprocess.CREATE_NO_WINDOW, startupinfo=si)


def main(argv=None, *, now=time.time, sleep=time.sleep, run=subprocess.run):
    p = argparse.ArgumentParser(prog='runner_watchdog')
    p.add_argument('--log', required=True)
    p.add_argument('--cycle-log', default=None)
    p.add_argument('--max-relaunches', type=int, default=5)
    p.add_argument('--window-s', type=float, default=600.0)
    p.add_argument('--backoff-base-s', type=float, default=2.0)
    p.add_argument('--stop-file', default=None)
    # v22x4 (gate registrado): STOP_DONO, a
    # sentinela sagrada gravada pelo PARAR TUDO do painel, checada
    # antes de CADA launch/relaunch e apos cada backoff (antes so
    # STOP legado e HALT_SISTEMA eram vistos).
    p.add_argument('--stop-dono-file', default=None)
    # v22x3 (decisão registrada): HALT_SISTEMA = parada automatica do
    # sistema (arquivo com motivo; o Driver pode limpar apos
    # diagnosticar). Tambem barra launch/relaunch, mas NAO e a
    # sentinela sagrada do dono.
    p.add_argument('--halt-file', default=None)
    p.add_argument('--db-path', default=None)
    # Saida do filho (stdout+stderr) anexada neste arquivo - usado
    # quando o watchdog roda sob um wrapper que redireciona streams so
    # em processo (supervisor Windows): o log de evidencia do runner
    # continua no MESMO arquivo que os gates leem.
    p.add_argument('--child-log', default=None)
    p.add_argument('cmd', nargs=argparse.REMAINDER)
    args = p.parse_args(argv)
    cmd = [c for c in args.cmd if c != '--']
    if os.name == 'nt' and cmd:
        import ntpath
        if ntpath.basename(cmd[0]).lower() == 'python.exe':
            windowless = ntpath.join(ntpath.dirname(cmd[0]), 'pythonw.exe')
            if os.path.isfile(windowless):
                cmd[0] = windowless
    if not cmd:
        p.error('comando do runner ausente (depois de --)')
    quedas = []

    def _registra(rec):
        rec = dict(rec, ts=round(now(), 3))
        with open(args.log, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(rec, allow_nan=False, sort_keys=True) + '\n')

    relaunches = 0
    while True:
        # v22w2 (Driver 00:06, SEGURANCA): STOP/PARAR TUDO vence SEMPRE:
        # checado ANTES de CADA launch (inclusive o primeiro) e logo
        # depois de CADA sleep de backoff - um STOP durante o backoff
        # NUNCA relanca o runner.
        if args.stop_dono_file and Path(args.stop_dono_file).exists():
            _registra(dict(event='stop_dono_file', relaunches=relaunches))
            return 0
        if args.stop_file and Path(args.stop_file).exists():
            _registra(dict(event='stop_file', relaunches=relaunches))
            return 0
        if args.halt_file and Path(args.halt_file).exists():
            _registra(dict(event='halt_sistema', relaunches=relaunches))
            return 0
        inicio = now()
        if args.child_log:
            with open(args.child_log, 'ab', buffering=0) as _out:
                proc = run(cmd, stdout=_out, stderr=subprocess.STDOUT,
                       **_hidden_spawn_kwargs())
        else:
            proc = run(cmd, **_hidden_spawn_kwargs())
        rc = getattr(proc, 'returncode', 1)
        duracao = round(now() - inicio, 3)
        if rc == 0:
            _registra(dict(event='clean_exit', duration_s=duracao,
                           relaunches=relaunches))
            return 0
        if rc == _RC_STOP_OWNER:
            # Runner parou por STOP do dono: propaga, NUNCA relanca.
            _registra(dict(event='stopped_by_owner', duration_s=duracao,
                           relaunches=relaunches))
            return 4
        if rc == _RC_NO_SIGNAL:
            # v22x3 (decisão registrada): fim de janela auditado sem sinal.
            # Benigno: sai limpo com 8, SEM relaunch e SEM escalacao.
            _registra(dict(event='window_end_no_signal',
                           duration_s=duracao, relaunches=relaunches))
            return 8
        if rc < 128 and rc not in _RC_RELANCAVEL:
            # Denylist de seguranca (2/3/5) ou rc desconhecido: PARA e
            # escala para revisao manual - erro de seguranca NUNCA
            # relanca (Driver 00:07).
            _registra(dict(event='escalate_manual_review', exit_code=rc,
                           duration_s=duracao, relaunches=relaunches))
            return 3
        _registra(dict(event='crash', exit_code=rc, duration_s=duracao,
                       traceback=_tail_traceback(args.cycle_log)))
        quedas.append(now())
        quedas = [q for q in quedas if now() - q <= args.window_s]
        if len(quedas) > args.max_relaunches:
            # Limite de taxa: PARA e pede revisao (nunca loop infinito
            # de processo quebrado; decisão registrada).
            _registra(dict(event='rate_limited',
                           relaunches=relaunches,
                           window_s=args.window_s,
                           max_relaunches=args.max_relaunches))
            return 3
        if _intents_pendentes(args.db_path):
            # Intent sentado em bought_unrecorded/unknown/uncertain:
            # segundo envio BLOQUEADO; processo parado nunca duplica
            # ordem. Revisao manual antes de qualquer relancamento.
            _registra(dict(event='intents_manual_review',
                           exit_code=rc, relaunches=relaunches))
            return 3
        relaunches += 1
        espera = min(args.backoff_base_s * (2 ** (relaunches - 1)), 60.0)
        _registra(dict(event='relaunch', attempt=relaunches,
                       wait_s=round(espera, 3)))
        sleep(espera)
        if args.stop_dono_file and Path(args.stop_dono_file).exists():
            _registra(dict(event='stop_dono_file', relaunches=relaunches))
            return 0
        if args.stop_file and Path(args.stop_file).exists():
            _registra(dict(event='stop_file', relaunches=relaunches))
            return 0
        if args.halt_file and Path(args.halt_file).exists():
            _registra(dict(event='halt_sistema', relaunches=relaunches))
            return 0


if __name__ == '__main__':
    raise SystemExit(main())
