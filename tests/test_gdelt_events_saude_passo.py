"""GDELT Events/GKG no /saude (opt-in ODT_GDELT_EVENTS_FETCH=1): o passo da
rodada roda 1 ciclo e registra gdelt_events e gdelt_gkg; default = nada."""
import asyncio
import logging

import scripts.news_runtime_service as svc
from engine.data import gdelt_events as ge
from engine.data import saude_fontes as sf


def _roda(tmp_path, monkeypatch, fake):
    monkeypatch.setattr(ge, 'run_events_cycle', fake)
    return asyncio.run(svc._gdelt_events_passo(
        tmp_path, logging.getLogger('t'), lambda: 5000.0,
        work_root=tmp_path, sleep=_sem_espera))


async def _sem_espera(_s):
    return None


def test_desligado_e_o_default(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_GDELT_EVENTS_FETCH', raising=False)
    chamou = []

    async def fake(db, **k):
        chamou.append(1)
        return {}
    assert _roda(tmp_path, monkeypatch, fake) == 'desligado'
    assert chamou == [] and not (tmp_path / 'saude-fontes').exists()


def test_ligado_registra_os_dois_tipos(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_GDELT_EVENTS_FETCH', '1')

    async def fake(db, **k):
        assert db.endswith('gdelt_events.sqlite')
        return {'details': [
            {'file_type': 'events', 'status': 'ok'},
            {'file_type': 'gkg', 'status': 'skipped_duplicate'},
            {'file_type': 'mentions', 'status': 'pending_geo'}]}
    assert _roda(tmp_path, monkeypatch, fake) == 'ok'
    r = sf.avalia(tmp_path, ('gdelt_events', 'gdelt_gkg'), agora=5010.0)
    assert r['gdelt_events']['estado'] == 'OK'
    assert r['gdelt_gkg']['estado'] == 'OK'


def test_erro_de_um_tipo_vira_falha_so_dele(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_GDELT_EVENTS_FETCH', '1')

    async def fake(db, **k):
        return {'details': [{'file_type': 'events', 'status': 'ok'},
                            {'file_type': 'gkg', 'status': 'error'}]}
    assert _roda(tmp_path, monkeypatch, fake) == 'falha'
    est = svc.estados_gdelt_events({'details': [
        {'file_type': 'events', 'status': 'ok'},
        {'file_type': 'gkg', 'status': 'error'}]})
    assert est == {'gdelt_events': (True, None),
                   'gdelt_gkg': (False, 'status_error')}


def test_excecao_registra_falha_nos_dois_e_nao_levanta(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_GDELT_EVENTS_FETCH', '1')

    async def fake(db, **k):
        raise RuntimeError('rede')
    assert _roda(tmp_path, monkeypatch, fake) == 'erro'
    r = sf.avalia(tmp_path, ('gdelt_events', 'gdelt_gkg'), agora=5010.0)
    assert r['gdelt_events']['estado'] == 'FALHA'
    assert r['gdelt_gkg']['estado'] == 'FALHA'


def test_tipo_sem_detalhe_nao_registra():
    assert svc.estados_gdelt_events({'details': []}) == {}
    assert svc.estados_gdelt_events(None) == {}


def test_throttle_um_ciclo_por_900s_e_folga_de_5s(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_GDELT_EVENTS_FETCH', '1')
    n = []
    esperas = []
    t = [1000.0]

    async def fake(db, **k):
        n.append(1)
        return {'details': [{'file_type': 'events', 'status': 'ok'},
                            {'file_type': 'gkg', 'status': 'ok'}]}

    async def sl(s):
        esperas.append(s)
    monkeypatch.setattr(ge, 'run_events_cycle', fake)

    def vai():
        return asyncio.run(svc._gdelt_events_passo(
            tmp_path, logging.getLogger('t'), lambda: t[0],
            work_root=tmp_path, sleep=sl))
    assert vai() == 'ok'
    t[0] += 60
    assert vai() == 'throttle'
    t[0] += 900
    assert vai() == 'ok'
    assert len(n) == 2 and esperas == [5, 5]


def test_launcher_liga_no_servico_de_noticias():
    import pathlib
    src = pathlib.Path('scripts/launcher_demo_continuo.py').read_text(
        encoding='utf-8')
    assert "_env_news['ODT_GDELT_EVENTS_FETCH'] = '1'" in src
