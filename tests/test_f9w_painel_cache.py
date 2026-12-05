# f9w (decisão registrada): cache imutavel dos assets /_next/static/* atras
# de cache_estatico=True (env OMNIDAYT_PAINEL_CACHE_ESTATICO=1 na API
# readonly). OFF por padrao: sem o kwarg nada muda (no-store nas APIs,
# sem header nos assets). Polling do painel por env de build com
# defaults inalterados (5000/10000).
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api.painel_estatico import add_painel_estatico

REPO = Path(__file__).resolve().parents[1]


def _painel(tmp_path, **kw):
    (tmp_path / '_next' / 'static' / 'x').mkdir(parents=True)
    (tmp_path / '_next' / 'static' / 'x' / 'a.js').write_text('//x')
    (tmp_path / 'index.html').write_text('<html></html>')
    app = FastAPI()
    add_painel_estatico(app, static_dir=str(tmp_path), **kw)
    return TestClient(app)


def test_cache_off_por_padrao(tmp_path):
    r = _painel(tmp_path).get('/_next/static/x/a.js')
    assert r.status_code == 200
    assert 'immutable' not in r.headers.get('Cache-Control', '')


def test_cache_on_so_nos_assets(tmp_path):
    c = _painel(tmp_path, cache_estatico=True)
    r = c.get('/_next/static/x/a.js')
    assert r.headers['Cache-Control'] == (
        'public, max-age=31536000, immutable')
    # HTML e fora de /_next/static/ seguem sem o cache imutavel
    r2 = c.get('/index.html')
    assert 'immutable' not in r2.headers.get('Cache-Control', '')


def test_defaults_de_polling_inalterados_no_fonte():
    page = (REPO / 'web' / 'app' / 'config' / 'config-extras.tsx').read_text(encoding='utf-8')  # reapontado p/ engrenagem, lote aprovado 04/12
    assert 'NEXT_PUBLIC_PAINEL_POLL_MS) || 5000' in page
    assert 'NEXT_PUBLIC_PAINEL_SHADOW_MS) || 10000' in page
    fx = (REPO / 'web' / 'app' / 'ForexStatusPanel.tsx').read_text(
        encoding='utf-8')
    assert 'NEXT_PUBLIC_PAINEL_POLL_MS) || 5000' in fx
