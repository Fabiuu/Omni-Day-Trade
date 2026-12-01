"""Gate do calendario oficial (ECB/FOMC/BEA) no caminho de entrada do runner.

Prova com evento de fixture que a entrada e bloqueada perto de evento forte,
liberada longe dele, e que sem contexto oficial nada muda (legado).
"""
import asyncio
from datetime import date

from engine.agents.forex_role_pipeline import prepare_role_readings
from engine.data.ff_calendar import FF_CALENDAR_URL
from engine.data.official_calendar_gate import official_gate_from_context

T0 = 1_000_770  # semana valida para o parse FF do guard
SYM = 'frxEURUSD'


def _ecb(epoch):
    return [{'title': 'ECB rate decision', 'epoch': epoch, 'start_utc': epoch,
             'currency': 'EUR', 'impact': 3, 'source': 'ECB', 'url': 'http://ecb.test',
             'date': date(1970, 1, 12)}]


def _ff_baixo():
    return [{'title': 'Algo', 'currency': 'USD', 'impact': 'Low', 'forecast': '',
             'previous': '', 'sourceURL': FF_CALENDAR_URL,
             'source': 'forex_factory', 'epoch': T0 + 86400}]


def _roles(official_gate=None, **kw):
    return prepare_role_readings(
        enabled=True, events=_ff_baixo(), symbol=SYM, as_of_epoch=T0,
        broker_market_open=True, usd_context=None, max_age_s=120,
        official_gate=official_gate)


def test_evento_oficial_na_janela_bloqueia():
    g = official_gate_from_context(SYM, T0, {'ECB': _ecb(T0 + 600)})
    assert g['block_new_entries'] is True and g['reason_code'] == 'official_calendar'
    assert 'known_time_window' in g['codes']


def test_evento_oficial_longe_libera():
    g = official_gate_from_context(SYM, T0, {'ECB': _ecb(T0 + 7200)})
    assert g['block_new_entries'] is False and g['reason_code'] == 'clear'


def test_sem_contexto_oficial_e_legado():
    assert official_gate_from_context(SYM, T0, None) is None


def test_contexto_corrompido_bloqueia_fail_closed():
    g = official_gate_from_context(SYM, T0, {'ECB': [{'title': 'x'}]})
    assert g['block_new_entries'] is True
    assert g['reason_code'] == 'official_calendar_invalid'
    g2 = official_gate_from_context(SYM, T0, 'lixo')
    assert g2['block_new_entries'] is True


def test_fonte_ausente_nao_bloqueia_por_padrao_mas_opt_in_sim():
    assert official_gate_from_context(SYM, T0, {})['block_new_entries'] is False
    g = official_gate_from_context(SYM, T0, {}, block_unavailable=True)
    assert g['block_new_entries'] is True


def test_par_sem_a_moeda_da_fonte_nao_e_afetado():
    g = official_gate_from_context('frxGBPJPY', T0, {'ECB': _ecb(T0 + 60)})
    assert g['block_new_entries'] is False


def test_guard_do_runner_bloqueia_com_gate_oficial_e_nao_libera_sem_ele():
    base = _roles(None)
    assert base['block_new_entries'] is False  # legado intacto
    og = official_gate_from_context(SYM, T0, {'ECB': _ecb(T0 + 600)})
    out = _roles(og)
    assert out['block_new_entries'] is True
    assert out['readings']['entry_timer']['reason_code'] == 'official_calendar'
    # gate oficial clear nunca libera um bloqueio do guard FF
    ff_bloq = prepare_role_readings(
        enabled=True, events=None, symbol=SYM, as_of_epoch=T0,
        broker_market_open=True, usd_context=None, max_age_s=120,
        official_gate={'block_new_entries': False})
    assert ff_bloq['block_new_entries'] is True


def test_runner_refresh_e_closure(monkeypatch):
    import importlib
    runner = importlib.import_module('scripts.aceite_1_live_demo')

    class Cal:
        def __init__(self):
            self.d = {}
            self.n = 0

        def get(self, s):
            return self.d.get(s)

        async def refresh(self, s):
            self.n += 1
            if s == 'BEA':
                raise RuntimeError('fora')
            self.d[s] = _ecb(T0 + 600) if s == 'ECB' else None

    cal = Cal()
    og = runner._gate_oficial_do_ciclo(cal, SYM, lambda: T0)
    assert og()['block_new_entries'] is False  # cache vazio, sem rede no closure
    asyncio.run(runner._refresca_calendario_oficial(cal))
    assert cal.n == 3  # BEA falhou e nao derrubou as outras
    assert og()['block_new_entries'] is True
    assert runner._gate_oficial_do_ciclo(None, SYM, lambda: T0)() is None


def test_parsers_reais_com_fixtures_passam_pela_ponte():
    from pathlib import Path
    from engine.data.bea_calendar import parse_bea_calendar
    from engine.data.economic_calendar import (parse_ecb_statistical_calendar,
                                               parse_fomc_calendar)
    rd = lambda f: Path('tests/fixtures/' + f).read_text(encoding='utf-8')
    ctx = {'ECB': parse_ecb_statistical_calendar(rd('ecb-stats-calendar.html')),
           'FOMC': parse_fomc_calendar(rd('fomc-full-20261118.html')),
           'BEA': parse_bea_calendar(rd('bea_calendar.html'))}
    ev = next(e for e in ctx['ECB'] if type(e.get('epoch')) is int)
    # longe de qualquer evento conhecido dos fixtures: nao e invalido
    g = official_gate_from_context(SYM, ev['epoch'] - 86400 * 400, ctx)
    assert g['reason_code'] != 'official_calendar_invalid'
    # dentro da janela do evento real do ECB: bloqueia
    g = official_gate_from_context(SYM, ev['epoch'] - 300, ctx)
    assert g['block_new_entries'] is True and 'known_time_window' in g['codes']


def test_sem_nenhum_calendario_bloqueia_com_alerta_explicito():
    # FF fora (events=None) e nenhuma fonte oficial viva
    og = official_gate_from_context(SYM, T0, {})
    out = prepare_role_readings(
        enabled=True, events=None, symbol=SYM, as_of_epoch=T0,
        broker_market_open=True, usd_context=None, max_age_s=120,
        official_gate=og)
    assert out['block_new_entries'] is True
    assert out['readings']['entry_timer']['reason_code'] == 'calendars_unavailable'
    # FF fora mas oficial viva: segue bloqueando (calendar_unknown), sem alerta de "nenhum"
    og2 = official_gate_from_context(SYM, T0, {'ECB': _ecb(T0 + 7200)})
    out2 = prepare_role_readings(
        enabled=True, events=None, symbol=SYM, as_of_epoch=T0,
        broker_market_open=True, usd_context=None, max_age_s=120,
        official_gate=og2)
    assert out2['block_new_entries'] is True
    assert out2['readings']['entry_timer']['reason_code'] == 'calendar_unknown'
    # sem runtime oficial (None): legado intacto
    out3 = prepare_role_readings(
        enabled=True, events=None, symbol=SYM, as_of_epoch=T0,
        broker_market_open=True, usd_context=None, max_age_s=120)
    assert out3['readings']['entry_timer']['reason_code'] == 'calendar_unknown'


def test_painel_projeta_os_novos_motivos_de_bloqueio(tmp_path):
    from engine.storage.db import connect, log_journal
    from engine.storage.forex_status import read_forex_status
    now = 1795089600
    scope = dict(broker='deriv', asset_class='forex', product='options',
                 contract_family='rise_fall', environment='demo',
                 symbol=SYM, duration_s=900)
    for codigo in ('official_calendar', 'official_calendar_invalid',
                   'calendars_unavailable'):
        db = tmp_path / (codigo + '.db')
        conn = connect(str(db))
        log_journal(conn, 'forex_directional_decision', dict(
            decision_id='d1', scope=scope, execution_allowed=False, votes=[]))
        log_journal(conn, 'forex_context_readings', dict(
            decision_id='d1', scope=scope, execution_allowed=False,
            readings={'entry_timer': dict(enabled=True, block_new_entries=True,
                                          reason_code=codigo)}))
        conn.execute('UPDATE journal SET ts=?', (now * 1000,))
        conn.commit()
        conn.close()
        res = read_forex_status(db, symbol=SYM, now_epoch=now)
        assert res['tokei']['status'] == 'observed'
        assert res['tokei']['reason_code'] == codigo
        assert res['tokei']['block_new_entries'] is True
