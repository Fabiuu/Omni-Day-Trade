"""Recusas DEMO no painel 24/7: leitura somente-leitura do work_root."""
import json
from pathlib import Path

from engine.application.forex_demo_refusal_log import create_demo_refusal_log
from engine.storage.forex_demo_memory_json import ler_recusas


def test_sem_arquivo_devolve_zero(tmp_path):
    d = ler_recusas(tmp_path)
    assert d['total'] == 0 and d['motivos'] == {} and d['authority'] == 'none'


def test_le_snapshot_e_dias(tmp_path):
    log = create_demo_refusal_log(enabled=True, persist_directory=tmp_path / 'refusals',
                                  dia_func=lambda: '2026-11-28')
    for _ in range(3):
        log.record(reason='sem_edge')
    log.record(reason='mercado_fechado')
    d = ler_recusas(tmp_path)
    assert d['total'] == 4
    assert d['motivos'] == {'sem_edge': 3, 'mercado_fechado': 1}
    assert d['dias']['2026-11-28']['sem_edge'] == 3


def test_somente_leitura_nao_cria_arquivos(tmp_path):
    ler_recusas(tmp_path)
    assert list(Path(tmp_path).iterdir()) == []


def test_rota_registrada_e_sem_escrita():
    src = Path('engine/api/painel_estatico.py').read_text(encoding='utf-8')
    assert "'/api/recusas', recusas_local, methods=['GET']" in src
    assert 'ler_recusas(forex_root)' in src
