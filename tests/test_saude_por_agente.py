"""/saude por agente LLM (agente_<nome>), opt-in no runner."""
import pathlib

import pytest

from engine.data import saude_fontes as sf


@pytest.fixture(autouse=True)
def _marcas_limpas(monkeypatch):
    monkeypatch.setattr(sf, '_MARCAS', {})
    monkeypatch.setattr(sf, '_ULT_DESCARGA', {})


def _grava(tmp_path):
    return sf.descarrega(tmp_path, agora=0.0, mono=1e9, intervalo_s=0)


def test_registro_so_em_memoria_sem_disco(tmp_path):
    sf.registra_agentes_llm(tmp_path, [dict(agent='favor', outcome='ok')],
                            agora=1000.0)
    assert list(tmp_path.rglob('*')) == []
    assert sf._MARCAS['agente_favor']['ok_t'] == 1000.0
    assert _grava(tmp_path) == ['agente_favor']
    assert sf.avalia_agentes(tmp_path, agora=1010.0)[
        'agente_favor']['estado'] == 'OK'


def test_grava_resultado_por_chamada_e_alerta_compara_os_dois(tmp_path):
    # erro depois ok (fallback salvou) = OK; ok depois erro = ATENCAO;
    # sem agregar por lote: os dois timestamps ficam guardados.
    rotas = [dict(agent='favor', outcome='erro', status=429),
             dict(agent='favor', outcome='ok', status=None),
             dict(agent='contra', outcome='ok', status=None),
             dict(agent='contra', outcome='erro', status=429),
             dict(agent=None, outcome='ok')]
    assert sf.registra_agentes_llm(tmp_path, rotas, agora=1000.0) == 4
    m = sf._MARCAS
    assert m['agente_favor']['erro_t'] < m['agente_favor']['ok_t']
    assert m['agente_contra']['ok_t'] < m['agente_contra']['erro_t']
    assert m['agente_favor']['n_erro'] == 1 and m['agente_favor']['n_ok'] == 1
    _grava(tmp_path)
    r = sf.avalia_agentes(tmp_path, agora=1010.0)
    assert r['agente_favor']['estado'] == 'OK'
    assert r['agente_contra']['estado'] == 'ATENCAO'
    assert r['agente_contra']['erro'] == 'http_429'


def test_agente_volta_a_ok_depois_de_sucesso(tmp_path):
    sf.registra_agentes_llm(tmp_path, [dict(agent='x', outcome='erro',
                                            error='Timeout')], agora=1.0)
    _grava(tmp_path)
    assert sf.avalia_agentes(tmp_path, agora=2.0)['agente_x']['erro'] == 'Timeout'
    sf.registra_agentes_llm(tmp_path, [dict(agent='x', outcome='ok')],
                            agora=3.0)
    sf.descarrega(tmp_path, agora=0.0, mono=2e9, intervalo_s=0)
    assert sf.avalia_agentes(tmp_path, agora=4.0)['agente_x']['estado'] == 'OK'


def test_painel_sem_agentes_e_identico_e_com_agentes_alerta(tmp_path):
    p0 = sf.painel_saude(tmp_path, agora=5000.0)
    assert 'agentes' not in p0
    sf.registra_agentes_llm(tmp_path, [dict(agent='risk_debate',
                                            outcome='erro', status=500)],
                            agora=4990.0)
    _grava(tmp_path)
    p1 = sf.painel_saude(tmp_path, agora=5000.0)
    assert p1['agentes']['agente_risk_debate']['estado'] == 'ATENCAO'
    assert any('agente_risk_debate' in t for t in p1['alertas'])


def test_runner_so_registra_com_flag_opt_in():
    import scripts.aceite_1_live_demo as m
    src = pathlib.Path(m.__file__).read_text(encoding='utf-8')
    assert "ODT_SAUDE_POR_AGENTE') == '1'" in src
