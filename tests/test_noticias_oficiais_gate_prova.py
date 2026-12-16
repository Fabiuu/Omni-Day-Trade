"""Prova do filtro de noticias oficiais (ECB/FOMC/BEA) com fixtures reais
das paginas oficiais: parser -> normalize -> gate, sem rede e sem inventar
evento. O comportamento conservador fica pinado: evento com hora conhecida
bloqueia na janela -15/+30 min qualquer que seja o impacto (BEA publica
impacto 0 ate no GDP; exigir impacto alto desligaria a fonte), e reuniao
FOMC sem hora derivada bloqueia o dia inteiro nos pares USD.
"""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from engine.data.bea_calendar import parse_bea_calendar
from engine.data.economic_calendar import (parse_ecb_statistical_calendar,
                                           parse_fomc_calendar)
from engine.data.official_calendar_gate import official_gate_from_context

NY = ZoneInfo('America/New_York')


def _ctx():
    rd = lambda f: Path('tests/fixtures/' + f).read_text(encoding='utf-8')
    return {'ECB': parse_ecb_statistical_calendar(rd('ecb-stats-calendar.html')),
            'FOMC': parse_fomc_calendar(rd('fomc-full-20261118.html')),
            'BEA': parse_bea_calendar(rd('bea_calendar.html'))}


def _meio_dia_ny(d):
    return int(datetime(d.year, d.month, d.day, 12, tzinfo=NY).timestamp())


def test_ecb_hicp_na_janela_bloqueia_eurusd():
    ctx = _ctx()
    hicp = next(e for e in ctx['ECB'] if e['impact'] == 3)
    g = official_gate_from_context('frxEURUSD', hicp['epoch'] - 300, ctx)
    assert g['block_new_entries'] is True
    assert 'known_time_window' in g['codes']
    g = official_gate_from_context('frxEURUSD', hicp['epoch'] - 7200,
                                   {'ECB': ctx['ECB']})
    assert g['block_new_entries'] is False


def test_ecb_evento_menor_com_hora_tambem_bloqueia_na_janela():
    # Conservador pinado: impacto 0 com hora conhecida bloqueia igual;
    # afrouxar isso desligaria o BEA inteiro (impacto 0 em tudo).
    ctx = _ctx()
    menor = next(e for e in ctx['ECB'] if e['impact'] == 0)
    g = official_gate_from_context('frxEURGBP', menor['epoch'] - 300,
                                   {'ECB': ctx['ECB']})
    assert g['block_new_entries'] is True
    assert 'known_time_window' in g['codes']


def test_bea_gdp_bloqueia_par_usd_e_nao_par_sem_usd():
    ctx = _ctx()
    gdp = next(e for e in ctx['BEA'] if 'GDP' in e['title'])
    g = official_gate_from_context('frxUSDJPY', gdp['epoch'] - 300, ctx)
    assert g['block_new_entries'] is True
    assert 'known_time_window' in g['codes']
    g = official_gate_from_context('frxEURGBP', gdp['epoch'] - 300,
                                   {'BEA': ctx['BEA']})
    assert g['block_new_entries'] is False


def test_fomc_sem_hora_bloqueia_o_dia_nos_pares_usd():
    ctx = _ctx()
    reuniao = next(e for e in ctx['FOMC']
                   if e['impact'] == 3 and e['date_start'].year == 2027)
    t = _meio_dia_ny(reuniao['date_end'])
    g = official_gate_from_context('frxUSDJPY', t, {'FOMC': ctx['FOMC']})
    assert g['block_new_entries'] is True
    assert 'unknown_time_high_impact' in g['codes']
    g = official_gate_from_context('frxEURGBP', t, {'FOMC': ctx['FOMC']})
    assert g['block_new_entries'] is False
    g = official_gate_from_context('frxUSDJPY', t + 3 * 86400,
                                   {'FOMC': ctx['FOMC']})
    assert g['block_new_entries'] is False


def test_fomc_notation_vote_nao_bloqueia():
    ctx = _ctx()
    voto = next(e for e in ctx['FOMC'] if e.get('kind') == 'notation_vote')
    g = official_gate_from_context('frxUSDJPY', _meio_dia_ny(voto['date_start']),
                                   {'FOMC': ctx['FOMC']})
    assert g['block_new_entries'] is False
