"""Diagnostico manual (ferramenta): replay temporal do scorecard DEMO.

Consumidor real de engine.agents.memory_replay: le as decisoes
liquidadas DEMO do journal + agents-memory pelo MESMO carregador do
runner (engine.data.peso_scorecard.decisoes_scorecard, somente
leitura) e recalcula o scorecard em cortes temporais, sem lookahead.
Serve para ver a evolucao da evidencia por agente/par/direcao antes de
qualquer decisao sobre peso; nao aplica peso, nao escreve, nao abre
rede e nao imprime contract_id nem dado de conta.

Uso:
  python scripts/replay_scorecard.py --db JOURNAL.sqlite --work-root PASTA
      [--passo-dias 7]

Saida: JSON em stdout (decisoes, cortes com scores agregados).
Conta fixa DEMO (diagnostico de desenvolvimento); REAL nao e lido aqui.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.agents.memory_replay import replay_cuts  # noqa: E402
from engine.data.peso_scorecard import decisoes_scorecard  # noqa: E402
from engine.ops.linkguard import is_link  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--db', required=True, help='journal SQLite (somente leitura)')
    ap.add_argument('--work-root', required=True,
                    help='pasta que contem agents-memory/')
    ap.add_argument('--passo-dias', type=int, default=7,
                    help='intervalo entre cortes temporais (1..90, padrao 7)')
    a = ap.parse_args(argv)
    if not 1 <= a.passo_dias <= 90:
        print('erro: --passo-dias deve estar em 1..90', file=sys.stderr)
        return 2
    db = Path(a.db)
    if is_link(db) or not db.is_file():
        print('erro: --db deve ser arquivo regular existente', file=sys.stderr)
        return 2
    work_root = Path(a.work_root)
    if not work_root.is_dir():
        print('erro: --work-root deve ser pasta existente', file=sys.stderr)
        return 2
    uri = 'file:' + quote(str(db.resolve()), safe='/') + '?mode=ro'
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.execute('PRAGMA query_only=ON')
        decisoes = decisoes_scorecard(
            conn, work_root, broker='deriv', product='options',
            environment='demo', provenance='demo_verified', conta='DEMO')
    finally:
        conn.close()
    cortes = replay_cuts(decisoes, step_s=a.passo_dias * 86400)
    saida = {
        'conta': 'DEMO',
        'decisoes': len(decisoes),
        'passo_dias': a.passo_dias,
        'cortes': [
            {
                'as_of_ts': corte.as_of_ts,
                'scores': [
                    {
                        'agent': s.agent,
                        'symbol': s.symbol,
                        'direction': s.direction,
                        'duration_s': s.duration_s,
                        'n': s.n,
                        'win_rate': round(s.win_rate, 6),
                        'multiplier': round(s.multiplier, 6),
                    }
                    for s in corte.scores
                ],
            }
            for corte in cortes
        ],
    }
    print(json.dumps(saida, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
