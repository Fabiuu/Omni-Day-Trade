"""Shutdown limpo grava heartbeat 'parado' com timestamp; leitor marca stale
(heartbeat > 2x intervalo em 'dormindo') sem depender do arquivo-stop."""
import asyncio
import json
import logging
import types

import scripts.news_runtime_service as svc
from engine.data import saude_fontes as sf


class _Cli:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def _hb(tmp_path, hb_at, state='dormindo', ativo=True):
    d = tmp_path / 'news-runtime' / 'news'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'news_service_heartbeat.json').write_text(json.dumps(
        {'schema': 1, 'service_active': ativo, 'state': state,
         'heartbeat_at': hb_at}), encoding='utf-8')


def test_shutdown_limpo_grava_parado_com_timestamp(tmp_path):
    stop = tmp_path / 'STOP_NEWS'
    stop.write_text('x')
    pasta = tmp_path / 'news'
    args = types.SimpleNamespace(
        stop_file=str(stop), status=str(pasta / 'news_runtime_status.json'),
        db=str(pasta / 'n.db'), root=str(tmp_path), context_output=None,
        include_reviewed_batch_two=False, include_geopolitics=False)
    reason = asyncio.run(svc._serve(
        args, logging.getLogger('t'), now=lambda: 4242.0,
        client_factory=lambda: _Cli()))
    doc = json.loads((pasta / svc.HEARTBEAT_ARQ).read_text(encoding='utf-8'))
    assert reason == 'stop_requested'
    assert doc['state'] == 'parado' and doc['service_active'] is False
    assert doc['heartbeat_at'] == 4242.0 and doc['stop_reason'] == 'stop_requested'


def test_heartbeat_normal_segue_ativo(tmp_path):
    svc._heartbeat(tmp_path, 'dormindo', lambda: 1.0, None, None)
    doc = json.loads((tmp_path / svc.HEARTBEAT_ARQ).read_text(encoding='utf-8'))
    assert doc['service_active'] is True and 'stop_reason' not in doc


def test_leitor_parado_limpo_nao_e_ativo_nem_falha(tmp_path):
    _hb(tmp_path, 10_000.0, state='parado', ativo=False)
    r = sf.avalia_status_noticias(tmp_path, agora=10_000.0 + 5000)
    assert r['estado'] == 'PARADO' and r['service_active_efetivo'] is False
    p = sf.painel_saude(tmp_path, agora=10_000.0 + 5000)
    assert not any('news_status FALHA' in a for a in p['alertas'])


def test_leitor_dormindo_velho_e_stale_sem_stop(tmp_path):
    _hb(tmp_path, 10_000.0)
    fresco = sf.avalia_status_noticias(tmp_path, agora=10_000.0 + 59)
    velho = sf.avalia_status_noticias(tmp_path, agora=10_000.0 + 61)
    assert fresco['stale'] is False and fresco['service_active_efetivo'] is True
    assert velho['stale'] is True and velho['service_active_efetivo'] is False
    assert velho['estado'] == 'OK'  # legado: FALHA so apos 15 min


def test_leitor_coletando_so_stale_apos_15min(tmp_path):
    _hb(tmp_path, 10_000.0, state='coletando')
    assert sf.avalia_status_noticias(tmp_path, agora=10_000.0 + 300)['stale'] is False
    assert sf.avalia_status_noticias(tmp_path, agora=10_000.0 + 901)['stale'] is True
