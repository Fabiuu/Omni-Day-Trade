"""Alerta de /saude pelo heartbeat do servico de noticias (>15 min sem
atualizar = parado). Dormindo entre rodadas de 45 min NAO alerta.
So informa; sem heartbeat = sem alerta."""
import asyncio
import json
import logging
import types
from pathlib import Path

import scripts.news_runtime_service as svc
from engine.data import saude_fontes as sf


def _hb(tmp_path, hb_at, state='dormindo'):
    d = tmp_path / 'news-runtime' / 'news'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'news_service_heartbeat.json').write_text(json.dumps(
        {'schema': 1, 'service_active': True, 'state': state,
         'heartbeat_at': hb_at}), encoding='utf-8')


def test_fresco_ok_e_sem_alerta(tmp_path):
    _hb(tmp_path, 10_000.0)
    p = sf.painel_saude(tmp_path, agora=10_000.0 + 600)
    assert p['news_status']['estado'] == 'OK'
    assert not any('news_status' in a for a in p['alertas'])


def test_parado_mais_de_15min_alerta(tmp_path):
    _hb(tmp_path, 10_000.0)
    p = sf.painel_saude(tmp_path, agora=10_000.0 + 901)
    assert p['news_status']['estado'] == 'FALHA'
    assert any(a.startswith('news_status FALHA') for a in p['alertas'])


def test_ausente_sem_alerta_falso(tmp_path):
    p = sf.painel_saude(tmp_path, agora=50_000.0)
    assert 'news_status' not in p
    assert not any('news_status' in a for a in p['alertas'])


def test_status_json_active_false_entre_rodadas_nao_alerta(tmp_path):
    d = tmp_path / 'news-runtime' / 'news'
    _hb(tmp_path, 10_000.0)
    (d / 'news_runtime_status.json').write_text(
        '{"active": false}', encoding='utf-8')
    p = sf.painel_saude(tmp_path, agora=10_000.0 + 60)
    assert p['news_status']['estado'] == 'OK'


def test_heartbeat_ilegivel_e_falha_sem_levantar(tmp_path):
    d = tmp_path / 'news-runtime' / 'news'
    d.mkdir(parents=True)
    (d / 'news_service_heartbeat.json').write_text('{x', encoding='utf-8')
    assert sf.avalia_status_noticias(tmp_path, agora=1.0)['estado'] == 'FALHA'


def test_servico_escreve_heartbeat_dormindo_e_coletando(tmp_path, monkeypatch):
    # heartbeat atomico: arquivo existe, JSON valido, service_active true
    t = [1000.0]
    svc._heartbeat(tmp_path, 'dormindo', lambda: t[0], 900.0, 3700.0)
    doc = json.loads((tmp_path / svc.HEARTBEAT_ARQ).read_text(
        encoding='utf-8'))
    assert doc['service_active'] is True and doc['state'] == 'dormindo'
    assert doc['heartbeat_at'] == 1000.0 and doc['next_round_at'] == 3700.0
    assert not list(tmp_path.glob('*.tmp*'))
