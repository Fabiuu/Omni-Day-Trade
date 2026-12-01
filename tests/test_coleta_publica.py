"""Coletor publico (porte do reviewed-v10): schemas por hash, ROOT sem default,
auto-INTERRUPTED pelo lock do kernel, lock vivo recusa, fonte 'coletor' da saude."""
import hashlib
import json
import time
from pathlib import Path

import pytest

from engine.ops import coleta_publica_deriv as cp


@pytest.fixture
def raiz(tmp_path):
    (tmp_path / 'state').mkdir()
    cp.configura_root(tmp_path)
    yield tmp_path
    cp.ROOT = cp.STATE = cp.DB = cp.LOCK = None
    cp.LOCK_HELD = False


def test_schemas_do_repo_batem_os_hashes_fixos():
    for nome, digest in cp.SCHEMA_HASHES.items():
        dados = (cp.SCHEMAS_DIR / nome).read_bytes()
        assert hashlib.sha256(dados).hexdigest() == digest, nome


def test_root_sem_default_falha_fechado():
    cp.ROOT = cp.STATE = cp.DB = cp.LOCK = None
    with pytest.raises(RuntimeError, match='COLETA_ROOT_REQUIRED'):
        cp.configura_root(None)
    with pytest.raises(RuntimeError, match='COLETA_ROOT_REQUIRED'):
        cp.configura_root('')
    assert cp.ROOT is None


def _run_orfao(store):
    store.db.execute("INSERT INTO runs VALUES('r0',100.0,NULL,'RUNNING')")
    store.db.execute("INSERT INTO sessions VALUES('s0','r0',101.0,NULL,'CONNECTING')")
    store.db.execute(
        "INSERT INTO ticks(session_id,epoch,quote,receipt,frame_hash,raw_frame,quality)"
        " VALUES('s0',1700000500,'1.1','1700000500.5','h','{}','OBSERVED')")


def test_run_sem_fim_com_lock_livre_vira_interrupted_com_ultimo_tick(raiz):
    with cp.Lock():
        store = cp.Store(initialize=True)
        _run_orfao(store)
        store.begin_run('r1')
        assert store.db.execute("SELECT status,ended IS NOT NULL FROM runs WHERE id='r0'").fetchone() == ('INTERRUPTED', 1)
        assert store.db.execute("SELECT status FROM sessions WHERE id='s0'").fetchone()[0] == 'INTERRUPTED'
        assert store.db.execute("SELECT status FROM runs WHERE id='r1'").fetchone()[0] == 'RUNNING'
        ev = store.db.execute("SELECT detail FROM events WHERE kind='RUN_INTERRUPTED_ORPHAN'").fetchone()
        d = json.loads(ev[0])
        assert d['run_id'] == 'r0' and d['last_tick_epoch'] == 1700000500
        assert d['proof'] == 'KERNEL_LOCK_FREE'
        store.close()


def test_sem_lock_em_maos_continua_recusando_run_sujo(raiz):
    with cp.Lock():
        store = cp.Store(initialize=True)
        _run_orfao(store)
        store.close()
    store = cp.Store()
    with pytest.raises(cp.Refused, match='PRIOR_RUN_UNCLEAN_REVIEW_REQUIRED'):
        store.begin_run('r1')
    assert store.db.execute("SELECT status FROM runs WHERE id='r0'").fetchone()[0] == 'RUNNING'
    with pytest.raises(cp.Refused, match='ORPHAN_DECISION_REQUIRES_LOCK'):
        store.interrupt_orphans()
    store.close()


def test_lock_vivo_recusa_segundo_dono(raiz):
    with cp.Lock():
        with pytest.raises(cp.Refused, match='COLLECTOR_ALREADY_OWNED'):
            cp.Lock().__enter__()
        assert cp.LOCK_HELD is True
    assert cp.LOCK_HELD is False


def test_fonte_coletor_da_saude_escreve_ok_throttled_e_erro(tmp_path, monkeypatch):
    from engine.data import saude_fontes
    monkeypatch.delenv('ODT_WORK_ROOT', raising=False)
    assert cp.saude_coletor(True) is False
    monkeypatch.setenv('ODT_WORK_ROOT', str(tmp_path))
    cp._SAUDE_T[0] = 0.0
    assert cp.saude_coletor(True, agora=1000.0) is True
    assert cp.saude_coletor(True, agora=1010.0) is False
    assert cp.saude_coletor(False, 'REVIEW_REQUIRED', agora=1020.0) is True
    doc = json.loads((tmp_path / 'saude-fontes' / 'saude_fontes.json').read_text(encoding='utf-8'))
    assert doc['coletor']['ultimo_ok'] == 1000.0
    assert doc['coletor']['erro'] == 'REVIEW_REQUIRED'
    assert 'coletor' in saude_fontes.FONTES_PAINEL


# --- fonte 'coletor': janela de mercado (fim de semana / feriado) ---
def _saude(tmp_path, monkeypatch, estado, t_ok):
    from engine.data import saude_fontes as sf
    monkeypatch.setenv('ODT_WORK_ROOT', str(tmp_path))
    assert cp.saude_coletor(True, agora=t_ok, intervalo=0, estado=estado) is True
    return sf


@pytest.mark.parametrize('dia', ['sabado', 'feriado'])
def test_coletor_em_calendar_wait_vivo_com_mercado_fechado_nao_da_falha(tmp_path, monkeypatch, dia):
    sf = _saude(tmp_path, monkeypatch, 'CALENDAR_WAIT', 1000.0)
    r = sf.avalia(tmp_path, ('coletor',), agora=1000.0 + 300, mercado_aberto=False)['coletor']
    assert r['estado'] == 'OK' and r['erro'] == 'mercado_fechado'


def test_coletor_morto_em_calendar_wait_com_mercado_fechado_da_falha(tmp_path, monkeypatch):
    sf = _saude(tmp_path, monkeypatch, 'CALENDAR_WAIT', 1000.0)
    r = sf.avalia(tmp_path, ('coletor',), agora=1000.0 + 901, mercado_aberto=False)['coletor']
    assert r['estado'] == 'FALHA'


def test_coletor_parado_limpo_com_mercado_fechado_fica_ok_e_aberto_sem_tick_falha(tmp_path, monkeypatch):
    sf = _saude(tmp_path, monkeypatch, 'PARADO', 1000.0)
    fechado = sf.avalia(tmp_path, ('coletor',), agora=1000.0 + 86400, mercado_aberto=False)['coletor']
    assert fechado['estado'] == 'OK' and fechado['erro'] == 'mercado_fechado'
    aberto = sf.avalia(tmp_path, ('coletor',), agora=1000.0 + 901, mercado_aberto=True)['coletor']
    assert aberto['estado'] == 'FALHA'


def test_coletor_coletando_aberto_com_tick_recente_ok(tmp_path, monkeypatch):
    sf = _saude(tmp_path, monkeypatch, 'COLETANDO', 1000.0)
    r = sf.avalia(tmp_path, ('coletor',), agora=1000.0 + 60, mercado_aberto=True)['coletor']
    assert r['estado'] == 'OK' and r['erro'] is None


def test_checa_modulos_lista_de_duplicatas_justificadas_exige_motivo(tmp_path):
    import importlib.util
    p = Path(__file__).resolve().parent.parent / 'scripts' / 'checa_modulos.py'
    s = importlib.util.spec_from_file_location('checa_modulos_t', p)
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
    (tmp_path / 'docs').mkdir()
    (tmp_path / 'docs' / 'DUPLICATAS_JUSTIFICADAS.txt').write_text(
        '# c\npairs/1 | porte com hash pinado\nsem_motivo/2 |\nsem_barra/1\n', encoding='utf-8')
    assert m.duplicatas_justificadas(tmp_path) == {'pairs/1': 'porte com hash pinado'}
    real = m.duplicatas_justificadas(Path(__file__).resolve().parent.parent)
    assert 'pairs/1' in real
