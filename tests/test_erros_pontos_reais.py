"""Pontos reais de emissao do log de erros (assistente 30/11). Local: Python,
sem Vercel/Supabase reais."""
import asyncio
import json
from pathlib import Path

import pytest

from engine.ops import erros_log as el


@pytest.fixture(autouse=True)
def _limpa(monkeypatch):
    monkeypatch.setenv('ODT_ERROS_LOG', '1')
    for d in (el._PENDENTES, el._ULT_EMISSAO, el._CONTAGEM):
        d.clear()
    el._RELAY['falhas'] = 0
    yield


def _linhas(raiz, nome='errors.jsonl'):
    p = Path(raiz) / nome
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text().splitlines() if x]


def test_off_nao_grava(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_ERROS_LOG', '0')
    assert el.pende_excecao('llm', ValueError()) is False
    assert el.verifica_sistema(tmp_path, ram_pct=99, disco_livre_mb=1) == []
    assert el.relay_falhou(tmp_path, ValueError(), limite=1) is False
    assert not (tmp_path / 'errors.jsonl').exists()


def test_llm_429_timeout_e_net(tmp_path):
    class R429:
        status_code = 429

    class E429(Exception):
        response = R429()

    class ReadTimeout(Exception):
        pass

    class ConnectError(Exception):
        pass

    assert el.pende_excecao('llm', E429())
    assert el.pende_excecao('llm', ReadTimeout())
    assert el.pende_excecao('llm', ConnectError())
    assert not el.pende_excecao('llm', ValueError('x'))
    assert el.drena_pendentes(tmp_path, agora=lambda: 1000) == 3
    cods = sorted(r['codigo'] for r in _linhas(tmp_path))
    assert cods == ['GROQ_429', 'LLM_TIMEOUT', 'NET_DOWN']
    # canal do relay recebe a linha com a solucao
    inv = _linhas(tmp_path, 'invalid-responses.jsonl')
    assert len(inv) == 3 and all('SOLUCAO' in r['body'] for r in inv)


def test_drena_limita_repeticao_e_conta(tmp_path):
    class ReadTimeout(Exception):
        pass
    for _ in range(5):
        el.pende_excecao('llm', ReadTimeout())
    assert el.drena_pendentes(tmp_path, agora=lambda: 1000) == 1
    el.pende_excecao('llm', ReadTimeout())
    assert el.drena_pendentes(tmp_path, agora=lambda: 1100) == 0
    assert el._CONTAGEM[('llm', 'LLM_TIMEOUT')] >= 5


def test_ram_e_disco(tmp_path):
    assert el.verifica_sistema(tmp_path, agora=lambda: 5000,
                               ram_pct=50, disco_livre_mb=9000) == []
    assert el.verifica_sistema(tmp_path, agora=lambda: 5000,
                               ram_pct=97, disco_livre_mb=100) == [
        'RAM_ALTA', 'DISCO_CHEIO']
    # repetido dentro do intervalo: nao regrava
    assert el.verifica_sistema(tmp_path, agora=lambda: 5100,
                               ram_pct=97, disco_livre_mb=100) == []


def test_relay_off_so_apos_3_falhas_e_reseta(tmp_path):
    e = RuntimeError('relay_http_500')
    assert not el.relay_falhou(tmp_path, e, agora=lambda: 1)
    assert not el.relay_falhou(tmp_path, e, agora=lambda: 2)
    assert el.relay_falhou(tmp_path, e, agora=lambda: 3)
    assert not el.relay_falhou(tmp_path, e, agora=lambda: 4)
    el.relay_ok()
    assert el._RELAY['falhas'] == 0
    assert [r['codigo'] for r in _linhas(tmp_path)] == ['RELAY_OFF']


def test_relay_loop_real_emite_relay_off(tmp_path, monkeypatch):
    from engine.application import forex_demo_relay as r
    monkeypatch.setattr(r, 'relay_configurado', lambda env=None: dict(
        url='http://x', key='k', segredo='s'))

    class Cli:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **k):
            raise ConnectionError('off')

    parado = {'stop': False}
    n = {'i': 0}

    async def sl(_s):
        n['i'] += 1
        if n['i'] >= 3:
            parado['stop'] = True

    monkeypatch.setattr(r, 'montar_status', lambda *a, **k: {'ts_epoch': 1})
    asyncio.run(r.relay_loop(tmp_path, parado, sleep=sl, agora=lambda: 10,
                             http_factory=Cli))
    assert [x['codigo'] for x in _linhas(tmp_path)] == ['RELAY_OFF']


def test_feed_403_macro(tmp_path):
    from engine.data import macro_oficial_fetch as m
    pasta = tmp_path / 'macro'
    m.busca_e_grava(pasta, agora=1_000_000.0, work_root=tmp_path,
                    http=lambda url, **k: (403, b''))
    rs = _linhas(tmp_path)
    assert rs and all(x['codigo'] == 'FEED_403' for x in rs)
    assert {x['modulo'] for x in rs} == {'macro_bls', 'macro_eurostat'}


def test_backup_falhou_drive(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'rbd', Path(__file__).resolve().parents[1] / 'scripts'
        / 'run_backup_daily.py')
    rbd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rbd)
    envio = dict(destination='drive_api', sent=False, drive='sem_credenciais')
    assert rbd.registra_envio_drive(tmp_path, envio, 2_000_000) is True
    rs = _linhas(tmp_path)
    assert rs[0]['codigo'] == 'BACKUP_FALHOU'
    assert 'sem_credenciais' in rs[0]['classe']
    assert rbd.registra_envio_drive(tmp_path, dict(
        destination='drive_api', sent=True), 3_000_000) is False


def test_llm_real_pende_no_except():
    src = (Path(__file__).resolve().parents[1] / 'engine' / 'agents'
           / 'llm.py').read_text()
    i = src.index('_erro_pende(_exc_http)')
    assert 'raise' in src[i:i + 80]


def test_token_fatal_e_loop_saude_ligados():
    src = (Path(__file__).resolve().parents[1] / 'scripts'
           / 'aceite_1_live_demo.py').read_text()
    assert "'TOKEN_DERIV_INVALIDO'" in src
    assert 'drena_pendentes, work_root' in src
    assert 'verifica_sistema, work_root' in src


def test_sanitizador_igual_ao_do_relay():
    from engine.application import forex_demo_relay as r
    assert el._RE_SEGREDO.pattern == r._RE_SEGREDO.pattern
    assert el.TEXTO_MAX == r.TEXTO_MAX
    t = 'x Bearer abc123 sk-ABCDEFGH12 y\nz'
    assert el._sanitiza(t) == r.sanitizar_erro(t)
