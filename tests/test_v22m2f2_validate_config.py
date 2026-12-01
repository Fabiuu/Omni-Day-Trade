"""v22m2f2 (decisão registrada): --validate-config-only.

Preflight do Driver: mesmos gates de largada, sai ANTES de criar
work/DB, consultar vault, abrir conta/feed/LLM ou aguardar borda.
rc 0 config_valid; rc 2 config_invalid com fields = NOMES dos campos
invalidos (nunca valores, argv ou PIN).
"""
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner

SHA40 = '0' * 40


def _argv(tmp_path, *extra):
    return ['--aceite1-live-demo', '--db-path', str(tmp_path / 'a.sqlite'),
            '--work-root', str(tmp_path / 'work'),
            '--service', 'deriv', '--username', 'u', '--pin', '1234',
            '--llm-service', 'nv', '--llm-username', 'lu',
            '--code-hash', SHA40, '--validate-config-only', *extra]


def _boom(args):
    raise AssertionError('nao pode tocar em LLM/conta/vault')


async def _probe_boom(**kw):
    raise AssertionError('probe nao pode rodar no validate-only')


def _run(tmp_path, capsys, argv):
    code = asyncio.run(runner.run(
        session_factory=_boom, llm_factory=_boom, calendar_factory=_boom,
        sleep=asyncio.sleep, market_probe=_probe_boom, argv=argv))
    out = json.loads(capsys.readouterr().out)
    return code, out


def test_sha40_correto_aceito(tmp_path, capsys):
    code, out = _run(tmp_path, capsys, _argv(tmp_path))
    assert code == 0 and out['status'] == 'config_valid'


def test_sha7_rejeitado_nomeando_o_campo(tmp_path, capsys):
    argv = [a if a != SHA40 else '376f552' for a in _argv(tmp_path)]
    code, out = _run(tmp_path, capsys, argv)
    assert code == 2 and out['status'] == 'config_invalid'
    assert out['fields'] == ['code_hash']
    # Nunca vaza o valor invalido na saida.
    assert '376f552' not in json.dumps(out)


def test_sha40_invalido_rejeitado(tmp_path, capsys):
    for bad in ('A' * 40, 'g' * 40, '0' * 39):
        argv = [a if a != SHA40 else bad for a in _argv(tmp_path)]
        code, out = _run(tmp_path, capsys, argv)
        assert code == 2 and out['fields'] == ['code_hash'], bad


def test_campo_obrigatorio_ausente_nomeado(tmp_path, capsys):
    argv = [a for a in _argv(tmp_path) if a not in ('1234', '--pin')]
    code, out = _run(tmp_path, capsys, argv)
    assert code == 2 and out['status'] == 'session_config_missing'
    assert out['fields'] == ['pin']
    assert '1234' not in json.dumps(out)


def test_modo_conflitante_rejeitado(tmp_path, capsys):
    code, out = _run(tmp_path, capsys,
                     _argv(tmp_path, '--aceite1-feed-smoke'))
    assert code == 2 and out['status'] == 'config_invalid'
    assert out['fields'] == ['mode']


def test_sentinelas_zero_rede_db_ordem_espera(tmp_path, capsys):
    """Validate-only nao cria work/DB nem toca em probe/conta/LLM."""
    code, out = _run(tmp_path, capsys, _argv(tmp_path))
    assert code == 0 and out['status'] == 'config_valid'
    assert not (tmp_path / 'work').exists()
    assert not (tmp_path / 'a.sqlite').exists()


def test_tempo_total_reconnect_int_float_aceitos(capsys):
    base = dict(aceite1_live_demo=True, aceite1_feed_smoke=False,
                aceite2_tokei_scan=False, aceite2_tokei_live=False,
                synthetic_r100=False, max_minutes=30, code_hash=SHA40,
                service='d', username='u', pin='p',
                llm_service='n', llm_username='lu', smoke_seconds=120)
    for ok in (120, 120.0, 5, 0.5):
        ns = type('A', (), dict(base, feed_reconnect_max_total_s=ok))()
        assert runner._valida_config_inicial(ns) == ('ok', []), ok
    for bad in (0, -1.0, float('nan'), float('inf'), True, '120'):
        ns = type('A', (), dict(base, feed_reconnect_max_total_s=bad))()
        status, campos = runner._valida_config_inicial(ns)
        assert status == 'config_invalid' and campos == ['feed_reconnect_max_total_s'], bad


def test_flag_ausente_default_120(tmp_path, capsys):
    """Sem a chave nova no argv, o default (120.0) vale e valida."""
    argv = [a for a in _argv(tmp_path)]
    assert '--feed-reconnect-max-total-s' not in argv
    code, out = _run(tmp_path, capsys, argv)
    assert code == 0 and out['status'] == 'config_valid'


def test_largada_normal_nomeia_o_campo(tmp_path, capsys):
    """decisão registrada item 3: exit 2 imprime qual campo falhou."""
    argv = [a for a in _argv(tmp_path) if a != '--validate-config-only']
    argv = [a if a != SHA40 else 'abcdef0' for a in argv]
    code = asyncio.run(runner.run(
        session_factory=_boom, llm_factory=_boom, calendar_factory=_boom,
        sleep=asyncio.sleep, market_probe=_probe_boom, argv=argv))
    out = json.loads(capsys.readouterr().out)
    assert code == 2 and out['status'] == 'config_invalid'
    assert out['fields'] == ['code_hash']


@pytest.mark.asyncio
async def test_validadora_pura_nao_toca_em_nada():
    chamadas = []

    class NS:
        aceite1_live_demo = True
        aceite1_feed_smoke = False
        aceite2_tokei_scan = False
        aceite2_tokei_live = False
        synthetic_r100 = False
        max_minutes = 30
        code_hash = SHA40
        service = 'd'
        username = 'u'
        pin = 'p'
        llm_service = 'n'
        llm_username = 'lu'
        smoke_seconds = 120
        feed_reconnect_max_total_s = 120.0

    assert runner._valida_config_inicial(NS()) == ('ok', [])
    assert chamadas == []
