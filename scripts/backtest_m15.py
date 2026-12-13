"""CLI do backtest M15 (item 6). Somente leitura; sem rede por padrao.

  python scripts/backtest_m15.py --candles-dir <pasta com <par>.json>
      [--payouts arq.json] [--payout 0.85] [--stake 1]
      [--grafico-ultimas N] [--json]

--coleta-publica baixa ~75 dias de velas M15 por par (~5000 uteis)
reutilizando analysis/candles.py: WS PUBLICO do motor (read-only, sem
token; o endpoint antigo devolve HTTP 520), paginacao pra tras,
validacao estrita e gravacao atomica. Grava SO em --candles-dir (cache
proprio do backtest, nunca em agents-memory). Falha de coleta (rede,
erro da corretora ou validacao): imprime o marcador
{"status":"sem_sinal","motivo":...,"mensagem":...} e sai com codigo 3
(distinto de crash; NUNCA 0 - verde com falha seria silencioso).
A "mensagem" e a 1a linha de str(exc), truncada e sanitizada (loginid
DOT+8 e credencial em URL substituidos): o marcador vai para artefato
publico do nightly, entao nunca vaza PII nem segredo.
"""
import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.backtest import backtest_m15 as bt  # noqa: E402

DIAS_COLETA = 75  # ~5000 velas uteis M15 (o count=5000 do coletor antigo)
SEM_SINAL_RC = 3  # saida distinta de crash; o artefato sobe com o marcador
MENSAGEM_MAX = 200  # marcador sem_sinal: 1a linha, truncada, sem PII
_LOGINID_RE = re.compile(r'DOT[0-9]{8}')
_URL_CRED_RE = re.compile(r'://[^/\s]*@')


def _mensagem_sem_sinal(exc):
    """Mensagem da excecao para o marcador sem_sinal: primeira linha,
    truncada, com loginid (DOT+8) e credencial em URL substituidos.
    Sem isso o proximo erro seria indiagnosticavel (so o tipo)."""
    texto = str(exc).splitlines()[0] if str(exc) else ''
    texto = _URL_CRED_RE.sub('://[credencial]@', texto)
    texto = _LOGINID_RE.sub('[loginid]', texto)
    return texto[:MENSAGEM_MAX]


def _motivo_sem_sinal(exc):
    """Motivo do marcador sem_sinal: 'rate_limited' SOMENTE para o HTTP
    429 final estruturado (InvalidStatus com response.status_code == 429),
    depois de esgotado o retry da #380. Os demais erros mantem o tipo da
    excecao. Deteccao estruturada, nunca pelo texto da excecao."""
    from websockets.exceptions import InvalidStatus
    resp = getattr(exc, 'response', None)
    if (isinstance(exc, InvalidStatus)
            and getattr(resp, 'status_code', None) == 429):
        return 'rate_limited'
    return type(exc).__name__


async def _coleta(symbols, destino, conectar=None):
    """Coleta pelo candles.py (endpoint publico do motor, paginacao e
    validacao estritas). Fail-closed: a primeira falha aborta tudo."""
    from analysis import candles as dl
    await dl.baixa_pares([s for s in symbols if s], str(destino),
                         dias=DIAS_COLETA, conectar=conectar)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--candles-dir', required=True)
    ap.add_argument('--payouts')
    ap.add_argument('--payout', type=float, default=bt.PAYOUT_PADRAO)
    ap.add_argument('--stake', type=float, default=bt.STAKE_PADRAO)
    ap.add_argument('--grafico-ultimas', type=int, default=0)
    ap.add_argument('--coleta-publica', default='',
                    help='lista de pares separados por virgula')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    if a.coleta_publica:
        try:
            asyncio.run(_coleta(a.coleta_publica.split(','), a.candles_dir))
        except Exception as exc:
            print(json.dumps({'mensagem': _mensagem_sem_sinal(exc),
                              'motivo': _motivo_sem_sinal(exc),
                              'status': 'sem_sinal'}, sort_keys=True))
            return SEM_SINAL_RC
    payouts = None
    if a.payouts:
        try:
            payouts = json.loads(Path(a.payouts).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            payouts = None
    r = bt.roda(bt.carrega_dir(a.candles_dir), payouts=payouts,
                payout=a.payout, stake=a.stake,
                grafico_ultimas=a.grafico_ultimas)
    print(json.dumps(r, sort_keys=True) if a.json else bt.texto(r))
    return 0


if __name__ == '__main__':
    sys.exit(main())
