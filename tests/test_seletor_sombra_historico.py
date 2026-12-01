"""Seletor sombra + historico local (pacote 6 onda 1, modulo 1: runtime de
selecao). sqlite SEMPRE ro (uri mode=ro): nenhum write passa."""
import asyncio
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.agents import seletor_sombra as ss  # noqa: E402

T0 = 1_700_000_040  # multiplo de 60


def _db(tmp_path, n=30, symbol='EURUSD'):
    p = tmp_path / 'candles.sqlite'
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT,"
              " open REAL, high REAL, low REAL, close REAL)")
    c.executemany("INSERT INTO candles VALUES (?,?,?,?,?,?,?)",
                  [(symbol, 60, T0 + 60 * i, 1.0, 1.1, 0.9, 1.05)
                   for i in range(n)])
    c.commit()
    c.close()
    return p


def _sel(start, end):
    from engine.agents.analysis_selection import AnalysisSelection
    return AnalysisSelection.from_json(json.dumps({
        'symbol': 'EURUSD', 'granularity_s': 60,
        'candle_type': 'standard_ohlc', 'display_type': 'candlestick',
        'history_start_epoch': start, 'history_end_epoch': end,
        'evidence_refs': []}), approved_symbols=['EURUSD'])


def test_abre_ro_write_falha(tmp_path):
    p = _db(tmp_path)
    c = ss.abre_historico_ro(p)
    for sql in ("INSERT INTO candles VALUES ('X',60,1,1,1,1,1)",
                "DELETE FROM candles", "CREATE TABLE t(a)",
                "UPDATE candles SET close=0"):
        with pytest.raises(sqlite3.OperationalError):
            c.execute(sql)
    c.close()
    c2 = sqlite3.connect(p)
    assert c2.execute("SELECT count(*) FROM candles").fetchone()[0] == 30
    c2.close()


def test_ro_nao_cria_arquivo_ausente(tmp_path):
    p = tmp_path / 'nao_existe.sqlite'
    with pytest.raises(sqlite3.OperationalError):
        ss.abre_historico_ro(p)
    assert not p.exists()


def test_serve_historico_e_arquivo_byte_identico(tmp_path):
    p = _db(tmp_path)
    antes = p.read_bytes()
    r = ss.servir_historico(_sel(T0, T0 + 600), 5, p, ['EURUSD'],
                            agora=T0 + 3600)
    assert r['historico'] == 'servido' and r['barras'] == 10
    assert p.read_bytes() == antes
    assert not list(tmp_path.glob('*-wal')) and not list(tmp_path.glob('*-journal'))


def test_historico_ausente_vira_registro_nunca_excecao(tmp_path):
    r = ss.servir_historico(_sel(T0, T0 + 600), 5, tmp_path / 'x.sqlite',
                            ['EURUSD'], agora=T0 + 3600)
    assert r['historico'] == 'erro'


def test_janela_sem_barras_vira_erro_com_codigo(tmp_path):
    p = _db(tmp_path)
    r = ss.servir_historico(_sel(T0 + 86400, T0 + 86460), 5, p, ['EURUSD'],
                            agora=T0 + 3600)
    assert r['historico'] == 'erro' and r.get('motivo')


def test_sombra_com_historico_registra_resumo(tmp_path):
    from engine.agents.medidor_cota import MedidorCota
    p = _db(tmp_path)

    class Llm:
        last_uso = None

        async def complete(self, s, u, m):
            return json.dumps({
                'symbol': 'EURUSD', 'granularity_s': 60,
                'candle_type': 'standard_ohlc', 'display_type': 'candlestick',
                'history_start_epoch': T0, 'history_end_epoch': T0 + 300,
                'evidence_refs': []})
    sel = ss.SeletorSombra(Llm(), MedidorCota(), approved_symbols=['EURUSD'],
                           historico_db=str(p))
    reg = asyncio.run(sel.rodar(5, 'ctx'))
    assert reg['resultado'] == 'valida'
    # cutoff = agora real (muito depois de T0): serve as 5 barras de T0
    assert reg['historico'] == 'servido' and reg['barras'] == 5


def test_sem_historico_db_o_comportamento_e_o_anterior():
    from engine.agents.medidor_cota import MedidorCota

    class Llm:
        last_uso = None

        async def complete(self, s, u, m):
            return json.dumps({
                'symbol': 'EURUSD', 'granularity_s': 60,
                'candle_type': 'standard_ohlc', 'display_type': 'candlestick',
                'history_start_epoch': 1000, 'history_end_epoch': 2000,
                'evidence_refs': []})
    reg = asyncio.run(ss.SeletorSombra(
        Llm(), MedidorCota(), approved_symbols=['EURUSD']).rodar(5, 'c'))
    assert 'historico' not in reg


def test_import_do_runtime_e_lazy_flag_off():
    src = Path(ss.__file__).read_text(encoding='utf-8')
    top = src.split('def abre_historico_ro')[0]
    assert 'agent_selection_runtime' not in top
