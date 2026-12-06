# v22x37b (decisão registrada): escopo DEMO da RESERVA/bind no universo
# de 25. O persist e IDENTICO nos caminhos aprovado e forcado
# (_persist_decision grava conta DEMO, duration_s 900, approved 1,
# stake 1); quem rejeitava par nao-major era o escopo do bind: o
# _decision aceita so os 3 majors, e extra_symbols NAO pode carregar
# frx (contrato v15, disjunto do namespace frx). Fix: parametro
# ADITIVO forex_symbols (default None = legado intacto) na cadeia
# _decision <- bind <- reserva/kernel. Dry 5b1e8077: AUDCHF
# reservation_refused por persisted_decision_not_demo_quote_scope.
import sqlite3
import types
from decimal import Decimal

import pytest

import scripts.aceite_1_live_demo as runner
from engine.application.forex_decision_quote import (
    QuotePreparationError, _decision)


def _conn():
    # _tx exige conexao autocommit (contrato do executor)
    conn = sqlite3.connect(':memory:', isolation_level=None)
    conn.execute('CREATE TABLE signals(id INTEGER PRIMARY KEY,'
                 'symbol TEXT,epoch INTEGER,regime TEXT,indicators TEXT,conta TEXT)')
    conn.execute('CREATE TABLE decisions(id INTEGER PRIMARY KEY,'
                 'signal_id INTEGER,direction TEXT,payout REAL,duration_s INTEGER,'
                 'approved INTEGER,stake REAL,reasons TEXT,conta TEXT)')
    return conn


def _args(**kw):
    return types.SimpleNamespace(**kw)


def test_forex_reserva_u25_cobre_o_universo_sem_os_majors():
    syms = ['frxEURUSD', 'frxAUDCHF', 'frxAUDCAD']
    assert runner._forex_syms_reserva(
        _args(universo_forex_25=True), syms) == frozenset(
        {'frxAUDCHF', 'frxAUDCAD'})


def test_forex_reserva_sem_u25_e_none_legado():
    assert runner._forex_syms_reserva(
        _args(universo_forex_25=False), ['frxAUDCHF']) is None


def test_forex_reserva_sem_flag_e_none():
    assert runner._forex_syms_reserva(_args(), ['frxAUDCHF']) is None


def test_decisao_forcada_nao_major_passa_com_forex_symbols():
    conn = _conn()
    sid, did = runner._persist_decision(
        conn, symbol='frxAUDCHF', direction='CALL', payout=1.9,
        epoch=1795613340, now_ms=1795613340000, quorum='nao',
        desempate='confianca', stake_usd=Decimal('1'))
    row = _decision(conn, did,
                    forex_symbols=frozenset({'frxAUDCHF'}),
                    stake_usd=Decimal('1'))
    assert row[2] == 'frxAUDCHF' and row[4] == 'CALL'


def test_cruzado_jpy_passa_com_forex_symbols():
    conn = _conn()
    sid, did = runner._persist_decision(
        conn, symbol='frxAUDJPY', direction='PUT', payout=1.8,
        epoch=1795613340, now_ms=1795613340000, quorum='nao', stake_usd=Decimal('1'))
    row = _decision(conn, did,
                    forex_symbols=frozenset({'frxAUDJPY'}), stake_usd=Decimal('1'))
    assert row[2] == 'frxAUDJPY' and row[4] == 'PUT'


def test_mesma_decisao_sem_forex_symbols_e_recusada():
    conn = _conn()
    sid, did = runner._persist_decision(
        conn, symbol='frxAUDCHF', direction='CALL', payout=1.9,
        epoch=1795613340, now_ms=1795613340000, quorum='nao', stake_usd=Decimal('1'))
    with pytest.raises(QuotePreparationError) as ei:
        _decision(conn, did, stake_usd=Decimal('1'))
    assert 'not_demo_quote_scope' in str(ei.value)


def test_forex_symbols_valida_formato():
    conn = _conn()
    sid, did = runner._persist_decision(
        conn, symbol='frxAUDCHF', direction='CALL', payout=1.9,
        epoch=1795613340, now_ms=1795613340000, stake_usd=Decimal('1'))
    with pytest.raises(QuotePreparationError) as ei:
        _decision(conn, did, forex_symbols=frozenset({'R_100'}), stake_usd=Decimal('1'))
    assert 'invalid_forex_symbols' in str(ei.value)
    with pytest.raises(QuotePreparationError):
        _decision(conn, did, forex_symbols={'frxAUDCHF'}, stake_usd=Decimal('1'))


def test_extra_symbols_frx_segue_recusado():
    # contrato v15 intacto: extra_symbols NUNCA carrega namespace frx
    conn = _conn()
    sid, did = runner._persist_decision(
        conn, symbol='frxAUDCHF', direction='CALL', payout=1.9,
        epoch=1795613340, now_ms=1795613340000, stake_usd=Decimal('1'))
    with pytest.raises(QuotePreparationError) as ei:
        _decision(conn, did, extra_symbols=frozenset({'frxAUDCHF'}), stake_usd=Decimal('1'))
    assert 'invalid_extra_symbols' in str(ei.value)


def test_decisao_aprovada_major_passa_sem_widening():
    conn = _conn()
    sid, did = runner._persist_decision(
        conn, symbol='frxEURUSD', direction='PUT', payout=1.9,
        epoch=1795613340, now_ms=1795613340000, stake_usd=Decimal('1'))
    row = _decision(conn, did, stake_usd=Decimal('1'))
    assert row[2] == 'frxEURUSD' and row[4] == 'PUT'
