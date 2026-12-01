"""ODT_VOTOS_LOG_REAL: model = rota real; Raiden como controle. OFF = legado."""
import json
import scripts.aceite_1_live_demo as m


class _Cli:
    def rota_real_por_papel(self):
        return {'favor': 'groq/openai/gpt-oss-20b'}


class _Ag:
    name = 'favor'
    model = 'nvidia/x'
    client = _Cli()


def _roda(tmp_path, monkeypatch, on):
    if on:
        monkeypatch.setenv('ODT_VOTOS_LOG_REAL', '1')
    else:
        monkeypatch.delenv('ODT_VOTOS_LOG_REAL', raising=False)
    col = {'records': {
        'favor': dict(status='available', action='CALL', confidence=0.45,
                      reason_code='call'),
        'analyst_volatility': dict(status='abstained', action=None,
                                   confidence=None,
                                   reason_code='volatility_filter_no_direction')}}
    m._export_votes_jsonl(tmp_path, 'E:1:2', col, agents=[_Ag()],
                          utc=lambda: 1760000000.0)
    return json.loads((tmp_path / 'votes-utc-2025-10-09.jsonl')
                      .read_text().splitlines()[0])


def test_off_e_legado(tmp_path, monkeypatch):
    l = _roda(tmp_path, monkeypatch, False)
    assert l['votes']['favor']['model'] == 'nvidia/x'
    assert 'model_configurado' not in l['votes']['favor']
    assert 'analyst_volatility' not in l['controles']


def test_on_grava_modelo_real_e_raiden(tmp_path, monkeypatch):
    l = _roda(tmp_path, monkeypatch, True)
    assert l['votes']['favor']['model'] == 'groq/openai/gpt-oss-20b'
    assert l['votes']['favor']['model_configurado'] == 'nvidia/x'
    c = l['controles']['analyst_volatility']
    assert c['nome'] == 'Raiden'
    assert c['reason_code'] == 'volatility_filter_no_direction'


def test_kairo_abstencao_grava_detalhe_e_indicadores(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_VOTOS_LOG_REAL', '1')
    col = {'records': {'analyst_technical': dict(
        status='abstained', action=None, confidence=None,
        reason_code='no_eligible_side')}}
    ctx = {'analyst_technical': {'indicators': {'adx': 12.5, 'rsi': 48.0,
                                                'nome': 'x'}}}
    m._export_votes_jsonl(tmp_path, 'E:1:2', col, agents=[], contexts=ctx,
                          utc=lambda: 1760000000.0)
    l = json.loads((tmp_path / 'votes-utc-2025-10-09.jsonl')
                   .read_text().splitlines()[0])
    k = l['votes']['analyst_technical']
    assert k['indicadores_usados'] == {'adx': 12.5, 'rsi': 48.0}
    assert type(k['ausencia_detalhe']) is str and k['ausencia_detalhe']


def test_kairo_off_nao_acrescenta(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_VOTOS_LOG_REAL', raising=False)
    col = {'records': {'analyst_technical': dict(
        status='abstained', action=None, confidence=None,
        reason_code='no_eligible_side')}}
    m._export_votes_jsonl(tmp_path, 'E:1:2', col, agents=[],
                          contexts={}, utc=lambda: 1760000000.0)
    l = json.loads((tmp_path / 'votes-utc-2025-10-09.jsonl')
                   .read_text().splitlines()[0])
    assert 'ausencia_detalhe' not in l['votes']['analyst_technical']


def test_resumo_so_com_flag_e_timing_only_no_allowlist(tmp_path, monkeypatch):
    l = _roda(tmp_path, monkeypatch, True)
    assert l['resumo'].startswith('E')
    assert 'favor=CALL@0.45[groq/openai/gpt-oss-20b]' in l['resumo']
    assert 'analyst_volatility=ABST(volatility_filter_no_direction)' in l['resumo']
    assert 'filtros:' in l['resumo']
    import pathlib
    src = pathlib.Path(m.__file__).read_text(encoding='utf-8')
    assert "'api_lag_s', 'timing_only'," in src


def test_resumo_ausente_com_flag_off(tmp_path, monkeypatch):
    assert 'resumo' not in _roda(tmp_path, monkeypatch, False)
