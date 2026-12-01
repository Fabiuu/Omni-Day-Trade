"""v22x37h: janela Deriv forex <5h (21:00:00-23:59:59 UTC) pulada."""
import importlib.util
import pathlib

_p = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / \
    'aceite_1_live_demo.py'
_spec = importlib.util.spec_from_file_location('runner_h', _p)
runner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(runner)

DIA = 86400 * 5


def test_janela_fechada_bordas():
    f = runner._janela_deriv_forex_fechada
    assert f('frxEURUSD', 900, DIA + 21 * 3600) is True
    assert f('frxEURUSD', 900, DIA + 23 * 3600 + 3599) is True
    assert f('frxEURUSD', 900, DIA + 21 * 3600 - 1) is False
    assert f('frxEURUSD', 900, DIA + 0) is False
    assert f('frxEURUSD', 900, DIA + 12 * 3600) is False


def test_nao_forex_ou_duracao_longa_nao_pula():
    f = runner._janela_deriv_forex_fechada
    assert f('R_100', 900, DIA + 22 * 3600) is False
    assert f('frxEURUSD', 5 * 3600, DIA + 22 * 3600) is False
    assert f(None, 900, DIA + 22 * 3600) is False


def test_motivo_no_runner_e_allowlist():
    src = _p.read_text(encoding='utf-8')
    assert src.count("gate_reason='janela_deriv_fechada'") == 2
    assert "refusals.record(reason='janela_deriv_fechada')" in src


def test_snapshot_diag_feed_sem_reconexao():
    class F:
        frames = 10
        bytes = 200
        last_mono = 0.0
    diag = {'api_ping_enviados': 3, 'api_pong_ok': 3, 'lixo': 'x'}
    r = runner._snapshot_diag_feed(diag, {'frxEURUSD': F()}, 100.0)
    assert r['api_ping_enviados'] == 3 and r['api_pong_ok'] == 3
    assert r['feed_conn_frames'] == 10 and r['feed_conn_bytes'] == 200
    assert r['feed_idade_pares'] == {'frxEURUSD': 100.0}
    assert 'lixo' not in r


def test_feed_diag_periodico_emite_sem_queda():
    import asyncio

    class F:
        frames = 1
        bytes = 2
        last_mono = 99.0
    linhas = []
    stop = {'stop': False}

    async def sleep(_s):
        if len(linhas) >= 1:
            stop['stop'] = True
        await asyncio.sleep(0)

    def log_cycle(**kw):
        linhas.append(kw)
        stop['stop'] = True

    asyncio.run(runner._feed_diag_periodico(
        {'frxEURUSD': F()}, stop, monotonic=lambda: 100.0, sleep=sleep,
        log_cycle=log_cycle, diag={'api_ping_enviados': 2},
        intervalo_s=1))
    assert linhas and linhas[0]['gate_reason'] == 'feed_diag_periodico'
    assert linhas[0]['api_ping_enviados'] == 2
    assert linhas[0]['feed_conn_frames'] == 1
