# checker OFFLINE do ensaio 2 (gate Tokei com fixture, decisão registrada +
# Driver 00:43 + correcoes t2b do Driver). READ-ONLY. Fontes reais:
#   cycle-log.jsonl (linhas do run-id), snapshot aninhado
#   refusals/DEMO/refusals.memory.json (campo "reasons") e o banco
#   (orders, order_intents, forex_demo_terminal_outbox, signals).
#   bloqueia: TODA linha tokei_blocked do run com tokei_events NAO vazio
#             (prova do reason_code interno high_impact_news; sem
#             evidencia reprova - dono), signals==0 (bloqueio ANTES do
#             persist), ZERO orders/intents/outbox, refusals com
#             reasons.tokei_blocked>=1.
#   libera:   ZERO tokei_blocked (linhas e refusals) e AO MENOS uma linha
#             de ciclo QUE PASSOU PELO GATE (no_quorum/panel_db_no_order);
#             linha infra (collect_window/feed_unavailable/...) NUNCA
#             conta - falso verde antes do gate (Driver, defeito 5).
# Tabela inexistente conta como 0 (nada pôde ser gravado nela); orders
# sempre existe (schema oficial). rc: 0 ok, 2 config, 4 dados, 5 reprova.
import argparse
import json
import sqlite3
import sys
from pathlib import Path

GATE_POS = ('no_quorum', 'panel_db_no_order')
TABELAS_ZERO = ('orders', 'order_intents', 'forex_demo_terminal_outbox')


def _fail(code, status, **fields):
    print(json.dumps(dict(status=status, **fields),
                     ensure_ascii=False, sort_keys=True))
    return code


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work-root', required=True)
    ap.add_argument('--db-path', required=True)
    ap.add_argument('--cenario', required=True,
                    choices=['bloqueia', 'libera'])
    ap.add_argument('--run-id', required=True)
    args = ap.parse_args()

    work_root = Path(args.work_root)
    db_path = Path(args.db_path)
    if 'ensaio2' not in work_root.name and 'tokei' not in work_root.name:
        return _fail(2, 'config_invalid',
                     detail='work_root sem marca de ensaio')
    if not work_root.is_dir() or not db_path.is_file():
        return _fail(2, 'config_invalid', detail='caminhos inexistentes')

    log_path = work_root / 'cycle-log.jsonl'
    linhas = []
    if log_path.is_file():
        try:
            for raw in log_path.read_text(encoding='utf-8').splitlines():
                try:
                    linhas.append(json.loads(raw))
                except ValueError:
                    continue
        except OSError:
            return _fail(4, 'dados_invalidos', detail='cycle_log_ilegivel')
    do_run = [ln for ln in linhas
              if type(ln) is dict and ln.get('run_id') == args.run_id]
    if not do_run:
        return _fail(4, 'dados_invalidos',
                     detail='sem_linhas_do_run', run_id=args.run_id)

    bloqueadas = [ln for ln in do_run
                  if ln.get('gate_reason') == 'tokei_blocked']
    pos_gate = [ln for ln in do_run if ln.get('gate_reason') in GATE_POS]

    refusals_tokei = 0
    snap = work_root / 'refusals' / 'DEMO' / 'refusals.memory.json'
    if snap.is_file():
        try:
            dados = json.loads(snap.read_text(encoding='utf-8'))
            razoes = (dados.get('reasons') if type(dados) is dict
                      else None)
            if type(razoes) is dict:
                refusals_tokei = int(razoes.get('tokei_blocked', 0))
        except (ValueError, TypeError, OSError):
            return _fail(4, 'dados_invalidos',
                         detail='refusals_ilegiveis')

    if args.cenario == 'bloqueia':
        if not bloqueadas:
            return _fail(5, 'reprovado', detail='sem_tokei_blocked',
                         linhas=len(do_run))
        for ln in bloqueadas:
            ev = ln.get('tokei_events')
            if type(ev) is not list or not ev:
                return _fail(5, 'reprovado', detail='sem_reason_code',
                             run_id=args.run_id)
        if refusals_tokei < 1:
            return _fail(5, 'reprovado', detail='refusals_sem_tokei')
    else:
        if bloqueadas or refusals_tokei:
            return _fail(5, 'reprovado', detail='tokei_blocked_indevido',
                         run_id=args.run_id)
        if not pos_gate:
            return _fail(5, 'reprovado',
                         detail='nenhum_ciclo_passou_pelo_gate',
                         run_id=args.run_id)

    uri = 'file:{}?mode=ro'.format(db_path.resolve())
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5)
    except sqlite3.Error:
        return _fail(4, 'dados_invalidos', detail='db_ilegivel')
    try:
        existentes = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for tabela in TABELAS_ZERO:
            if tabela in existentes and conn.execute(
                    'SELECT COUNT(*) FROM ' + tabela).fetchone()[0]:
                return _fail(5, 'reprovado',
                             detail='ordem_ou_intencao:' + tabela)
        if 'signals' not in existentes:
            return _fail(4, 'dados_invalidos', detail='tabela_ausente:signals')
        n_signals = conn.execute('SELECT COUNT(*) FROM signals').fetchone()[0]
        if args.cenario == 'bloqueia' and n_signals:
            return _fail(5, 'reprovado',
                         detail='signal_gravado_em_ciclo_bloqueado')
        cols = {r[1] for r in conn.execute('PRAGMA table_info(signals)')}
        if 'conta' not in cols:
            return _fail(4, 'dados_invalidos',
                         detail='auditoria_conta_falhou')
        rows = conn.execute(
            "SELECT DISTINCT conta FROM signals WHERE conta IS NOT NULL"
        ).fetchall()
        if any(r[0] != 'DEMO' for r in rows):
            return _fail(4, 'dados_invalidos',
                         detail='auditoria_conta_falhou')
    except sqlite3.Error:
        return _fail(4, 'dados_invalidos', detail='db_ilegivel')
    finally:
        conn.close()

    return _fail(0, 'ok', cenario=args.cenario,
                 linhas_do_run=len(do_run),
                 tokei_blocked=len(bloqueadas),
                 ciclos_pos_gate=len(pos_gate))


if __name__ == '__main__':
    sys.exit(main())
