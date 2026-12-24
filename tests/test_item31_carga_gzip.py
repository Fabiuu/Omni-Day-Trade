# Item 31: carga fria do painel servia o export sem compressao
# (fonte+CSS+JS ~1,8 MB). Com static_dir, GZip comprime respostas
# >= 1 KB quando o cliente aceita; sem Accept-Encoding, intacto.
from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api.painel_estatico import add_painel_estatico


def _painel(tmp_path):
    (tmp_path / '_next' / 'static' / 'x').mkdir(parents=True)
    (tmp_path / '_next' / 'static' / 'x' / 'a.js').write_text(
        'var x = 1;\n' * 2000)
    (tmp_path / 'index.html').write_text('<html>' + 'a' * 4000 + '</html>')
    app = FastAPI()
    add_painel_estatico(app, static_dir=str(tmp_path))
    return TestClient(app)


def test_asset_grande_vem_gzip(tmp_path):
    r = _painel(tmp_path).get(
        '/_next/static/x/a.js', headers={'Accept-Encoding': 'gzip'})
    assert r.status_code == 200
    assert r.headers.get('Content-Encoding') == 'gzip'
    # TestClient descompacta: corpo integro e menor no fio
    assert 'var x = 1;' in r.text
    assert int(r.headers['Content-Length']) < 2000


def test_sem_accept_encoding_intacto(tmp_path):
    r = _painel(tmp_path).get(
        '/_next/static/x/a.js', headers={'Accept-Encoding': 'identity'})
    assert r.status_code == 200
    assert 'Content-Encoding' not in r.headers
    assert len(r.content) > 20000
