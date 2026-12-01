"""Seletor sombra + artefato de decisao (pacote 6 onda 1, modulo 3:
selection_decision_artifact). So memoria, so leitura."""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.agents import seletor_sombra as ss  # noqa: E402

T0 = 1_700_000_040


def _sel(start, end):
    from engine.agents.analysis_selection import AnalysisSelection
    return AnalysisSelection.from_json(json.dumps({
        'symbol': 'EURUSD', 'granularity_s': 60,
        'candle_type': 'standard_ohlc', 'display_type': 'candlestick',
        'history_start_epoch': start, 'history_end_epoch': end,
        'evidence_refs': []}), approved_symbols=['EURUSD'])


def _db(tmp_path, n=40):
    p = tmp_path / 'c.sqlite'
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE candles (symbol TEXT, granularity_s INT, epoch INT,"
              " open REAL, high REAL, low REAL, close REAL)")
    c.executemany("INSERT INTO candles VALUES (?,?,?,?,?,?,?)",
                  [('EURUSD', 60, T0 + 60 * i, 1 + i * .01, 1.02 + i * .01,
                    .98 + i * .01, 1.01 + i * .01) for i in range(n)])
    c.commit()
    c.close()
    return p


def test_artefato_montado_e_verificado_contra_o_recibo(tmp_path):
    p = _db(tmp_path)
    antes = p.read_bytes()
    out = {}
    r = ss.servir_historico(_sel(T0, T0 + 2400), 9105, p, ['EURUSD'],
                            agora=T0 + 86400, saida=out)
    assert r['artefato'] == 'ok' and len(r['artefato_digest']) == 64
    art = out['artefato']
    assert art['agent_count'] == 1 and art['decision'] is None
    assert set(art['comparisons']) == {'sma:14', 'ema:14', 'rsi:14', 'atr:14'}
    assert art['agents'][0]['proposed_by'] == 'seletor_sombra'
    assert r['selection_id'] == out['receipt']['selection_id']
    # o recibo carrega relogio (known_at/elapsed): o digest NAO e estavel entre
    # rodadas, e o orcamento do round e cumulativo por round_id no processo
    out2 = {}
    r2 = ss.servir_historico(_sel(T0, T0 + 2400), 9106, p, ['EURUSD'],
                             agora=T0 + 86400, saida=out2)
    assert r2['artefato'] == 'ok'
    assert out2['receipt']['pages_used'] == out['receipt']['pages_used']
    assert p.read_bytes() == antes


def test_sem_saida_nada_e_devolvido_alem_do_resumo(tmp_path):
    p = _db(tmp_path)
    r = ss.servir_historico(_sel(T0, T0 + 2400), 9105, p, ['EURUSD'],
                            agora=T0 + 86400)
    assert 'receipt' not in r and 'pages' not in r and 'artefato' in r


def test_falha_do_artefato_vira_codigo_e_nao_derruba_o_historico(monkeypatch):
    import engine.data.selection_decision_artifact as sda

    def boom(*a, **k):
        raise sda.DecisionArtifactError('invalid_entry')
    monkeypatch.setattr(sda, 'build_decision_artifact', boom)

    class R:
        def to_dict(self):
            return {}
    assert ss._artefato('r', R(), [], None)['artefato'] == 'erro'


def test_no_diretorio_nada_novo_e_criado(tmp_path):
    p = _db(tmp_path)
    antes = sorted(x.name for x in tmp_path.iterdir())
    ss.servir_historico(_sel(T0, T0 + 2400), 9105, p, ['EURUSD'], agora=T0 + 86400)
    assert sorted(x.name for x in tmp_path.iterdir()) == antes


def test_import_do_artefato_e_lazy():
    src = Path(ss.__file__).read_text(encoding='utf-8')
    assert 'selection_decision_artifact' not in src.split('def _artefato')[0]


def _sel_sym(sym):
    class S:
        symbol = sym
    return S()


def test_comparacao_sim_nao_indeterminado():
    reg = {'indicadores': {'sma14': {}, 'rsi14': {}}, 'selection_id': 'x',
           'artefato_digest': 'd'}
    c = ss.comparacao('EURUSD', _sel_sym('EURUSD'), reg)
    assert c['concordancia'] == 'sim' and c['par_atual'] == 'EURUSD'
    assert c['indicadores_usados'] == ['rsi14', 'sma14']
    assert c['selecao_id'] == 'x' and c['artefato_digest'] == 'd'
    assert ss.comparacao('GBPUSD', _sel_sym('EURUSD'), reg)[
        'concordancia'] == 'nao'
    for ausente in (None, '', 5):
        c = ss.comparacao(ausente, _sel_sym('EURUSD'), reg)
        assert c['concordancia'] == 'indeterminado' and c['par_atual'] is None
    assert ss.comparacao('EURUSD', _sel_sym(None), {})[
        'concordancia'] == 'indeterminado'
