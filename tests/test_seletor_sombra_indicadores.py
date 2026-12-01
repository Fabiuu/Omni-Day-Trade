"""Seletor sombra + indicadores (pacote 6 onda 1, modulo 2: selection_indicators)."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.agents import seletor_sombra as ss  # noqa: E402

T0 = 1_700_000_040


def _sel(start, end):
    import json
    from engine.agents.analysis_selection import AnalysisSelection
    return AnalysisSelection.from_json(json.dumps({
        'symbol': 'EURUSD', 'granularity_s': 60,
        'candle_type': 'standard_ohlc', 'display_type': 'candlestick',
        'history_start_epoch': start, 'history_end_epoch': end,
        'evidence_refs': []}), approved_symbols=['EURUSD'])


def _db(tmp_path, n=40, grad=True):
    p = tmp_path / 'c.sqlite'
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT,"
              " open REAL, high REAL, low REAL, close REAL)")
    rows = []
    for i in range(n):
        base = 1.0 + (i * 0.01 if grad else 0)
        rows.append(('EURUSD', 60, T0 + 60 * i, base, base + 0.02, base - 0.02,
                     base + 0.01))
    c.executemany("INSERT INTO candles VALUES (?,?,?,?,?,?,?)", rows)
    c.commit()
    c.close()
    return p


def test_indicadores_calculados_e_arquivo_intacto(tmp_path):
    p = _db(tmp_path)
    antes = p.read_bytes()
    r = ss.servir_historico(_sel(T0, T0 + 60 * 40), 5, p, ['EURUSD'],
                            agora=T0 + 86400)
    ind = r['indicadores']
    assert set(ind) == {'sma14', 'ema14', 'rsi14', 'atr14'}
    # 40 barras fechadas com close subindo 0,01: a SMA14 e a media dos 14 ultimos
    esperado = sum(1.0 + i * 0.01 + 0.01 for i in range(26, 40)) / 14
    assert abs(ind['sma14']['valor'] - esperado) < 1e-9
    assert ind['rsi14']['valor'] == 100.0 or ind['rsi14']['valor'] > 90
    assert ind['atr14']['valor'] > 0
    assert all(v['continuidade'] == 'continuous' for v in ind.values())
    assert p.read_bytes() == antes


def test_poucas_barras_da_none_honesto(tmp_path):
    p = _db(tmp_path, n=5)
    r = ss.servir_historico(_sel(T0, T0 + 300), 5, p, ['EURUSD'],
                            agora=T0 + 86400)
    assert r['indicadores']['sma14']['valor'] is None
    assert r['indicadores']['sma14']['barras_usadas'] == 0


def test_falha_de_indicador_vira_codigo_nunca_excecao(monkeypatch):
    import engine.data.selection_indicators as si

    def boom(*a, **k):
        raise si.IndicatorError('invalid_n')
    monkeypatch.setattr(si, 'compute_over_pages', boom)
    out = ss._indicadores([{'x': 1}])
    assert out['sma14'] == {'erro': 'invalid_n'}


def test_import_do_modulo_de_indicadores_e_lazy():
    src = Path(ss.__file__).read_text(encoding='utf-8')
    assert 'selection_indicators' not in src.split('def _indicadores')[0]
