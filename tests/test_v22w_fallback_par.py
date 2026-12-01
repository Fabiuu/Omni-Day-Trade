# v22w (decisão registrada): fallback simples de par DEMO -
# operado primeiro, alternativos so com snapshot fresco E payout>=1.75
# (fail-closed); desenhado para o seletor-ativo assumir sem retrabalho.
import argparse
from decimal import Decimal

import scripts.aceite_1_live_demo as runner


class _Feed:
    def __init__(self, saudavel=True, payout=1.9, quebra=False):
        self._saudavel = saudavel
        self._odt_gross_payout = payout
        self._quebra = quebra
        self.chamadas = 0

    def snapshot(self, utc, mono):
        self.chamadas += 1
        if self._quebra:
            raise RuntimeError('snapshot quebrado')
        return {'ok': self._saudavel}


def _monkey_gate(monkeypatch):
    # Isola a ORDEM/filtro do helper; o gate de frescor em si e coberto
    # pelos testes de _snapshot_available.
    monkeypatch.setattr(runner, '_snapshot_available',
                        lambda view: bool(view.get('ok')))


def test_operado_primeiro_mesmo_doente(monkeypatch):
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(saudavel=False, payout=None),
             'frxGBPUSD': _Feed(saudavel=True, payout=1.9)}
    ordem = runner._ordem_pares_com_fallback(
        ['frxEURUSD', 'frxGBPUSD'], feeds, utc=lambda: 0,
        monotonic=lambda: 0.0)
    assert ordem == ['frxEURUSD', 'frxGBPUSD']


def test_alternativo_sem_snapshot_fresco_fica_de_fora(monkeypatch):
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(saudavel=True),
             'frxGBPUSD': _Feed(saudavel=False, payout=2.0),
             'frxUSDJPY': _Feed(saudavel=True, payout=2.0)}
    ordem = runner._ordem_pares_com_fallback(
        list(feeds), feeds, utc=lambda: 0, monotonic=lambda: 0.0)
    assert ordem == ['frxEURUSD', 'frxUSDJPY']


def test_alternativo_exige_payout_minimo_comprovado(monkeypatch):
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(),
             'frxGBPUSD': _Feed(payout=1.70),   # abaixo de 1.75
             'frxUSDJPY': _Feed(payout=1.75)}   # exatamente 1.75: entra
    ordem = runner._ordem_pares_com_fallback(
        list(feeds), feeds, utc=lambda: 0, monotonic=lambda: 0.0)
    assert ordem == ['frxEURUSD', 'frxUSDJPY']


def test_alternativo_sem_payout_ou_snapshot_quebrado_fica_de_fora(
        monkeypatch):
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(),
             'frxGBPUSD': _Feed(payout=None),      # payout desconhecido
             'frxUSDJPY': _Feed(quebra=True)}      # snapshot levanta
    ordem = runner._ordem_pares_com_fallback(
        list(feeds), feeds, utc=lambda: 0, monotonic=lambda: 0.0)
    assert ordem == ['frxEURUSD']


def test_payout_decimal_aceito(monkeypatch):
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(),
             'frxGBPUSD': _Feed(payout=Decimal('1.80'))}
    ordem = runner._ordem_pares_com_fallback(
        list(feeds), feeds, utc=lambda: 0, monotonic=lambda: 0.0)
    assert ordem == ['frxEURUSD', 'frxGBPUSD']


def test_feed_ausente_fica_de_fora(monkeypatch):
    _monkey_gate(monkeypatch)
    ordem = runner._ordem_pares_com_fallback(
        ['frxEURUSD', 'frxGBPUSD'], {'frxEURUSD': _Feed()},
        utc=lambda: 0, monotonic=lambda: 0.0)
    assert ordem == ['frxEURUSD']


def _args(**kw):
    base = dict(feed_reconnect='off', feed_reconnect_infinito=False,
                feed_reconnect_max_total_s=120.0,
                code_hash='a' * 40, feed_tick_watchdog_s=None,
                aceite1_live_demo=True, aceite1_feed_smoke=False,
                aceite2_tokei_scan=False, aceite2_tokei_live=False,
                synthetic_r100=False, max_minutes=60,
                max_minutes_ensaio=None, smoke_seconds=None,
                e4_memory_enabled=False, ensaio_recursos=False,
                persist_panel_db=None, tokei_fixture_json=None,
                token_probe_s=None, feed_fallback_par=False,
                symbols=None)
    base.update(kw)
    return argparse.Namespace(**base)


def test_flag_fallback_exige_universo_completo():
    # Com --symbols estreitando o universo: config_invalid (o fallback
    # precisa do conjunto completo de candidatos, decisão registrada).
    status, campos = runner._valida_config_inicial(
        _args(feed_fallback_par=True, symbols='frxEURUSD'))
    assert status == 'config_invalid'
    assert 'feed_fallback_par' in campos
    # Com --synthetic-r100: config_invalid (forex DEMO puro).
    status, campos = runner._valida_config_inicial(
        _args(feed_fallback_par=True, synthetic_r100=True))
    assert status == 'config_invalid'
    # Universo completo: valida.
    status, _ = runner._valida_config_inicial(_args(feed_fallback_par=True))
    assert status in ('ok', 'disabled')


def test_gate_fallback_exige_universo_completo():
    # Contrato do lado do runner (Driver 00:20): --feed-fallback-par e
    # BOOLEANO e so passa no universo completo - qualquer --symbols ou
    # --synthetic-r100 = config_invalid nomeando feed_fallback_par.
    from types import SimpleNamespace
    base = dict(aceite1_live_demo=True, aceite1_feed_smoke=False,
                aceite2_tokei_scan=False, aceite2_tokei_live=False,
                feed_fallback_par=True, feed_reconnect_infinito=False,
                smoke_seconds=30, max_minutes=30, max_minutes_ensaio=None,
                code_hash=None, e4_memory_enabled=False,
                ensaio_recursos=False, feed_reconnect='off',
                feed_reconnect_max_total_s=120, feed_tick_watchdog_s=None,
                persist_panel_db=False, tokei_fixture_json=None,
                token_probe_s=10)
    ok = runner._valida_config_inicial(SimpleNamespace(
        synthetic_r100=False, symbols=None, **base))
    assert ok == ('ok', []) or ok[0] not in ('config_invalid',), ok
    for kwargs in (dict(synthetic_r100=True, symbols=None),
                   dict(synthetic_r100=False, symbols='frxEURUSD')):
        status, campos = runner._valida_config_inicial(
            SimpleNamespace(**base, **kwargs))
        assert status == 'config_invalid'
        assert 'feed_fallback_par' in campos


def test_candidatos_universo_formato_do_seletor(monkeypatch):
    # v22x (commit 6, decisão registrada): a lista de candidatos sai no
    # formato do seletor - um dict por par com symbol, payout (Decimal
    # ou None) e feed_ok (snapshot fresco/disponivel). Par sem feed ou
    # com snapshot quebrado NUNCA derruba a lista.
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(saudavel=True, payout=1.9),
             'frxGBPUSD': _Feed(saudavel=False, payout=2.0),
             'frxUSDJPY': _Feed(quebra=True, payout='1.9')}
    candidatos = runner._candidatos_universo(
        ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY', 'frxAUDCAD'],
        feeds, utc=lambda: 0, monotonic=lambda: 0.0)
    assert candidatos == [
        dict(symbol='frxEURUSD', payout=Decimal('1.9'), feed_ok=True),
        dict(symbol='frxGBPUSD', payout=Decimal('2.0'), feed_ok=False),
        dict(symbol='frxUSDJPY', payout=None, feed_ok=False),
        dict(symbol='frxAUDCAD', payout=None, feed_ok=False)]


def test_candidatos_universo_vazio_e_ordem_preservada(monkeypatch):
    _monkey_gate(monkeypatch)
    assert runner._candidatos_universo(
        [], {}, utc=lambda: 0, monotonic=lambda: 0.0) == []
    assert runner._candidatos_universo(
        None, None, utc=lambda: 0, monotonic=lambda: 0.0) == []
    feeds = {'frxEURUSD': _Feed(payout=1.80),
             'frxGBPUSD': _Feed(payout=1.90)}
    ordem = runner._ordem_pares_com_fallback(
        ['frxEURUSD', 'frxGBPUSD'], feeds, utc=lambda: 0,
        monotonic=lambda: 0.0)
    assert ordem == ['frxEURUSD', 'frxGBPUSD']


def _args_pv(par=None, fallback=False):
    from types import SimpleNamespace
    return SimpleNamespace(par_validado_dry=par, feed_fallback_par=fallback)


def test_ordem_borda_par_validado_fail_closed(monkeypatch):
    # v22x2 (Driver 00:30): BUY amarrado ao par validado no DRY -
    # a borda ve SOMENTE ele, mesmo com fallback ligado e outros
    # candidatos saudaveis; par ausente do universo = sem despacho.
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(saudavel=True, payout=2.0),
             'frxGBPUSD': _Feed(saudavel=True, payout=2.0)}
    ordem = runner._ordem_borda_ciclo(
        _args_pv('frxGBPUSD', fallback=True),
        ['frxEURUSD', 'frxGBPUSD'], feeds, utc=lambda: 0,
        monotonic=lambda: 0.0)
    assert ordem == ['frxGBPUSD']
    assert runner._ordem_borda_ciclo(
        _args_pv('frxUSDJPY', fallback=True),
        ['frxEURUSD', 'frxGBPUSD'], feeds, utc=lambda: 0,
        monotonic=lambda: 0.0) == []


def test_ordem_borda_sem_pino_preserva_fallback_e_universo(monkeypatch):
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(saudavel=False, payout=None),
             'frxGBPUSD': _Feed(saudavel=True, payout=1.9)}
    assert runner._ordem_borda_ciclo(
        _args_pv(None, fallback=True),
        ['frxEURUSD', 'frxGBPUSD'], feeds, utc=lambda: 0,
        monotonic=lambda: 0.0) == ['frxEURUSD', 'frxGBPUSD']
    assert runner._ordem_borda_ciclo(
        _args_pv(None, fallback=False),
        ['frxEURUSD', 'frxGBPUSD'], feeds, utc=lambda: 0,
        monotonic=lambda: 0.0) == ['frxEURUSD', 'frxGBPUSD']


def test_gate_par_validado_dry(monkeypatch):
    # v22x2 (Driver 00:30): --par-validado-dry fora do universo ou
    # desconhecido = config_invalid nomeando o campo; dentro = passa.
    from types import SimpleNamespace
    base = dict(aceite1_live_demo=True, aceite1_feed_smoke=False,
                aceite2_tokei_scan=False, aceite2_tokei_live=False,
                feed_fallback_par=False, feed_reconnect_infinito=False,
                smoke_seconds=30, max_minutes=30, max_minutes_ensaio=None,
                code_hash=None, e4_memory_enabled=False,
                ensaio_recursos=False, feed_reconnect='off',
                feed_reconnect_max_total_s=120,
                feed_tick_watchdog_s=None, persist_panel_db=False,
                tokei_fixture_json=None, token_probe_s=10)
    ok = runner._valida_config_inicial(SimpleNamespace(
        synthetic_r100=False, symbols=None,
        par_validado_dry='frxGBPUSD', **base))
    assert ok[0] != 'config_invalid', ok
    for pv, syms in (('frxXXXXXX', None), ('frxUSDJPY', 'frxEURUSD'),
                     ('', None), (123, None)):
        status, campos = runner._valida_config_inicial(SimpleNamespace(
            synthetic_r100=False, symbols=syms, par_validado_dry=pv,
            **base))
        assert status == 'config_invalid', (pv, syms)
        assert 'par_validado_dry' in campos


# v22x36j (decisão registrada): na DEMO o piso 1.75 NAO e duro no SELETOR -
# alternativo abaixo de 1.75 entra com snapshot FRESCO + payout
# conhecido (a marcacao payout_abaixo_piso e a exigencia de conta
# DEMO confirmada ficam no gate de decisao, cobertas em
# test_v22x3_piso_demo.py / test_v22x10_demo96_sem_veto_reserva.py).
def test_demo_alternativo_abaixo_do_piso_entra(monkeypatch):
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(),
             'frxGBPUSD': _Feed(payout=1.74),   # abaixo de 1.75
             'frxUSDJPY': _Feed(payout=1.80)}
    ordem = runner._ordem_pares_com_fallback(
        list(feeds), feeds, utc=lambda: 0, monotonic=lambda: 0.0,
        demo_relax_piso=True)
    assert ordem == ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY']


def test_demo_alternativo_sem_snapshot_fresco_nao_entra(monkeypatch):
    # snapshot fresco continua OBRIGATORIO mesmo com o piso relaxado
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(),
             'frxGBPUSD': _Feed(saudavel=False, payout=1.74),
             'frxUSDJPY': _Feed(payout=1.74)}
    ordem = runner._ordem_pares_com_fallback(
        list(feeds), feeds, utc=lambda: 0, monotonic=lambda: 0.0,
        demo_relax_piso=True)
    assert ordem == ['frxEURUSD', 'frxUSDJPY']


def test_fora_da_demo_piso_segue_duro(monkeypatch):
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(),
             'frxGBPUSD': _Feed(payout=1.74),
             'frxUSDJPY': _Feed(payout=1.80)}
    ordem = runner._ordem_pares_com_fallback(
        list(feeds), feeds, utc=lambda: 0, monotonic=lambda: 0.0,
        demo_relax_piso=False)
    assert ordem == ['frxEURUSD', 'frxUSDJPY']


def test_ordem_borda_ciclo_liga_relax_so_com_perfil_demo96(monkeypatch):
    _monkey_gate(monkeypatch)
    feeds = {'frxEURUSD': _Feed(), 'frxGBPUSD': _Feed(payout=1.74)}
    base = dict(feed_fallback_par=True, par_validado_dry=None)
    args_demo = argparse.Namespace(**base, perfil_demo_96=True)
    args_sem = argparse.Namespace(**base, perfil_demo_96=False)
    kw = dict(utc=lambda: 0, monotonic=lambda: 0.0)
    assert runner._ordem_borda_ciclo(args_demo, list(feeds), feeds,
                                     **kw) == ['frxEURUSD', 'frxGBPUSD']
    assert runner._ordem_borda_ciclo(args_sem, list(feeds), feeds,
                                     **kw) == ['frxEURUSD']
