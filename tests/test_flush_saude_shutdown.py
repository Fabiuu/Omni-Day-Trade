"""Shutdown limpo grava o ultimo estado de saude (marcas em memoria)."""
import pathlib

import pytest

import scripts.aceite_1_live_demo as m
from engine.data import saude_fontes as sf


@pytest.fixture(autouse=True)
def _limpa(monkeypatch):
    monkeypatch.setattr(sf, '_MARCAS', {})
    monkeypatch.setattr(sf, '_ULT_DESCARGA', {})


def test_flush_final_ignora_intervalo_e_grava_agentes(tmp_path):
    sf.registra_agentes_llm(tmp_path, [dict(agent='favor', outcome='ok')])
    # descarga periodica acabou de gravar 'agente_favor' (intervalo ativo)
    assert sf.descarrega(tmp_path) == ['agente_favor']
    sf.registra_agentes_llm(tmp_path, [dict(agent='favor', outcome='erro',
                                            status=429)])
    assert sf.descarrega(tmp_path) == []          # barrado pelo intervalo
    assert m.flush_saude_final(tmp_path) == ['agente_favor']
    assert sf.avalia_agentes(tmp_path)['agente_favor']['estado'] == 'ATENCAO'


def test_flush_final_sem_work_root_ou_erro_nao_levanta():
    assert m.flush_saude_final(None) == []
    assert m.flush_saude_final('/nonexistent/x/y') == []


def test_shutdown_do_runner_chama_o_flush_depois_de_cancelar_o_loop():
    src = pathlib.Path(m.__file__).read_text(encoding='utf-8')
    i = src.index('*[_t for _t in (_stooq_task, _warmup_boot_task,')
    j = src.index('flush_saude_final(work_root, mono=monotonic())', i)
    assert 0 < j - i < 900
