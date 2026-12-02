"""Guarda Tokei: janela parametrizada/aprendida realmente APLICADA + fail-closed.

Testes de COMPORTAMENTO: chamam o gate de producao (prepare_role_readings) e
conferem aceite/recusa nas bordas. NENHUM teste le fonte do runner/pipeline:
teste que le fonte quebra a cada refactor (decisao registrada).

O que cada teste prova:
- test_borda_antes_aplicada: a janela base bloqueia 15min antes do evento e
  libera fora dela; com fator aprendido 2.0 a borda anda para 30min e o guard
  carrega learned_before_min/learned_after_min/learned_window_factor.
- test_borda_depois_aplicada: idem na borda depois (base 30min -> aprendida 60min).
- test_janela_so_alarga_nunca_encolhe: fator < 1, zero, negativo ou invalido
  mantem a base 15/30 (widen-only, decisao registrada) e NAO emite chaves
  learned_*.
- test_controles_impacto_e_moeda: so impacto High na moeda do par (ou All)
  bloqueia; Medium/Low e moeda de fora do par nao bloqueiam.
- test_fail_closed_sem_calendario: calendario ausente, vazio ou invalido
  BLOQUEIA com calendar_unknown - nunca libera por falta de config.
"""
import datetime as dt
import time

from engine.agents.forex_role_pipeline import prepare_role_readings
from engine.data.ff_calendar import FF_CALENDAR_URL

BASE_ANTES_MIN = 15
BASE_DEPOIS_MIN = 30
FATOR_APRENDIDO = 2.0
APRENDIDA_ANTES_MIN = 30
APRENDIDA_DEPOIS_MIN = 60


def _edge_meio_da_semana():
    """Quarta-feira 12:00 UTC da semana corrente: evento e as_of ficam sempre
    dentro da mesma semana do calendario (sem flakiness de borda semanal)."""
    agora = int(time.time())
    d = dt.datetime.fromtimestamp(agora, tz=dt.timezone.utc).date()
    segunda = d - dt.timedelta(days=d.weekday())
    meio = dt.datetime(segunda.year, segunda.month, segunda.day, 12, 0,
                       tzinfo=dt.timezone.utc)
    return int(meio.timestamp()) + 2 * 86400


def _evento(epoch, currency='EUR', impact='High'):
    return dict(title='CPI (YoY)', currency=currency, impact=impact,
                forecast='1.0%', previous='0.9%', sourceURL=FF_CALENDAR_URL,
                source='forex_factory', epoch=epoch)


def _guard(events, as_of, factor=1.0, symbol='frxEURUSD'):
    out = prepare_role_readings(enabled=True, events=events, symbol=symbol,
                                as_of_epoch=as_of, broker_market_open=True,
                                usd_context=None, max_age_s=300,
                                tokei_factor=factor)
    return out['readings']['entry_timer']


def test_borda_antes_aplicada():
    edge = _edge_meio_da_semana()
    ev = [_evento(edge)]
    # janela base: bloqueia 1min dentro, libera 1min fora
    assert _guard(ev, edge - (BASE_ANTES_MIN * 60 - 60))['block_new_entries'] is True
    assert _guard(ev, edge - (BASE_ANTES_MIN * 60 + 60))['block_new_entries'] is False
    # janela aprendida (fator 2.0): a borda anda para 30min e fica visivel
    g = _guard(ev, edge - (APRENDIDA_ANTES_MIN * 60 - 60), factor=FATOR_APRENDIDO)
    assert g['block_new_entries'] is True
    assert g.get('learned_before_min') == APRENDIDA_ANTES_MIN
    assert g.get('learned_after_min') == APRENDIDA_DEPOIS_MIN
    assert g.get('learned_window_factor') == FATOR_APRENDIDO
    assert _guard(ev, edge - (APRENDIDA_ANTES_MIN * 60 + 60),
                  factor=FATOR_APRENDIDO)['block_new_entries'] is False


def test_borda_depois_aplicada():
    edge = _edge_meio_da_semana()
    ev = [_evento(edge)]
    assert _guard(ev, edge + (BASE_DEPOIS_MIN * 60 - 60))['block_new_entries'] is True
    assert _guard(ev, edge + (BASE_DEPOIS_MIN * 60 + 60))['block_new_entries'] is False
    assert _guard(ev, edge + (APRENDIDA_DEPOIS_MIN * 60 - 60),
                  factor=FATOR_APRENDIDO)['block_new_entries'] is True
    assert _guard(ev, edge + (APRENDIDA_DEPOIS_MIN * 60 + 60),
                  factor=FATOR_APRENDIDO)['block_new_entries'] is False


def test_janela_so_alarga_nunca_encolhe():
    edge = _edge_meio_da_semana()
    ev = [_evento(edge)]
    for fator_ruim in (0.5, 0, -1, 'x', None):
        g = _guard(ev, edge - (BASE_ANTES_MIN * 60 - 60), factor=fator_ruim)
        assert g['block_new_entries'] is True, fator_ruim
        assert 'learned_before_min' not in g, fator_ruim
        assert 'learned_after_min' not in g, fator_ruim
        assert _guard(ev, edge - (BASE_ANTES_MIN * 60 + 60),
                      factor=fator_ruim)['block_new_entries'] is False, fator_ruim


def test_controles_impacto_e_moeda():
    edge = _edge_meio_da_semana()
    assert _guard([_evento(edge, impact='Medium')], edge)['block_new_entries'] is False
    assert _guard([_evento(edge, impact='Low')], edge)['block_new_entries'] is False
    assert _guard([_evento(edge, currency='JPY')], edge)['block_new_entries'] is False
    g = _guard([_evento(edge, currency='All')], edge)
    assert g['block_new_entries'] is True
    assert g['reason_code'] == 'high_impact_news'


def test_fail_closed_sem_calendario():
    edge = _edge_meio_da_semana()
    for eventos in ([], None, ['nao-e-dict'], [dict(title='x')]):
        g = _guard(eventos, edge)
        assert g['block_new_entries'] is True, eventos
        assert g['reason_code'] in ('calendar_unknown', 'calendars_unavailable'), eventos
