"""Trava (decisão registrada; falha se cripto voltar.

Varre o repositorio rastreado (git ls-files) fora de vendor/, CHANGELOG, PROGRESS,
fixtures e binarios. Testes que afirmam AUSENCIA de cripto ficam na lista
PERMITIDOS_TESTE (arquivo -> motivo)."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PADRAO = re.compile(r'\b(btc|btcusdt|ethusdt|eth|usdt|crypto|cripto|binance|bybit|coinmarketcap|coinmetrics|fear_greed)\b'
                    r'|alternative\.me|fng_indice|_fng_forex_ativo|ODT_FNG_FOREX|cointelegraph', re.I)
EXCLUI_PREFIXOS = ('vendor/', 'tests/fixtures', 'web/node_modules/', 'web/public/')
EXCLUI_ARQUIVOS = {'CHANGELOG.md', 'PROGRESS.md', 'tests/test_v22x37zz33_sem_cripto.py'}
EXT = ('.py', '.md', '.txt', '.ts', '.tsx', '.js', '.mjs', '.json', '.sh', '.ps1', '.cmd', '.toml', '.yml', '.yaml', '.html', '.css')
# crypto de bibliotecas (import crypto do node) nao e cripto-moeda
IGNORA_LINHA = re.compile(r"from 'crypto'|from \"crypto\"|require\('crypto'\)")
PERMITIDOS_TESTE = {
    'tests/test_65_domain_isolation.py', 'tests/test_75_confidence_validation.py', 'tests/test_77_shadow_api.py',
    'tests/test_78_reporting.py', 'tests/test_81_smoke_shadow_e2e.py', 'tests/test_90_shadow_preview.py',
    'tests/test_99_capture_cli_adversarial.py', 'tests/test_87_myfxbook_sentiment.py',
    'tests/test_67_public_capture.py', 'tests/test_93_forex_context_adversarial.py',
    'tests/test_directional_contract.py', 'tests/test_forex_universe_contract.py',
    'tests/test_runners_review.py', 'tests/test_v22x36f_stooq_fng.py', 'tests/test_76_domain_isolation.py',
}  # afirmam ausencia/rejeicao de cripto


def _arquivos():
    from tests.helpers.arquivos_rastreados import rastreados
    out = rastreados(ROOT)
    for rel in out:
        if not rel or rel in EXCLUI_ARQUIVOS or rel in PERMITIDOS_TESTE or rel.startswith(EXCLUI_PREFIXOS):
            continue
        if rel.endswith(EXT) and (ROOT / rel).is_file():
            yield rel


def test_sem_cripto_no_repositorio_rastreado():
    achados = []
    for rel in _arquivos():
        for i, linha in enumerate((ROOT / rel).read_text(encoding='utf-8', errors='replace').splitlines(), 1):
            if PADRAO.search(linha) and not IGNORA_LINHA.search(linha):
                achados.append('%s:%d' % (rel, i))
    assert achados == [], achados[:30]
