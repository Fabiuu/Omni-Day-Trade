"""v22x36b (Driver 15:35, bloco 2): a FastAPI estatica do pacote le os
dados REAIS que o PC ja tem (forex_root local), sem Supabase e SEM
tocar o engine 18131 em execucao:
- GET /api/forex/relay/status -> montar_status(work_root) (state.json
  do launcher + cycle-log + recibos), mesmo shape da linha odt_status;
- GET /api/forex/relay/trades -> espelho real ops/DEMO/ (shape
  odt_trades; lista vazia = sem trades, nunca inventado);
- /api/forex/history e /api/continuo/status -> leitura local ro em
  vez do proxy; falta de fonte = 503 honesto.
Default OFF: sem forex_root, nada disto existe (byte-identico)."""
import hashlib
import json
import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api.painel_estatico import add_painel_estatico

CID = 21597425119


def _work_root(tmp_path):
    root = tmp_path / 'work'
    (root / 'ops' / 'DEMO').mkdir(parents=True)
    (root / 'evidence').mkdir()
    estado = {'schema_version': 1, 'ts_epoch': int(time.time()) - 5, 'pid': 1,
              'status': 'operando', 'conta': 'DEMO',
              'stats_dia': {'resultado_dia': 0.9, 'trades_dia': 1,
                            'limite_diario': None,
                            'parada_automatica': None,
                            'wins_dia': 1, 'losses_dia': 0,
                            'wins_total': 4, 'losses_total': 2}}
    (root / 'state.json').write_text(json.dumps(estado),
                                     encoding='utf-8')
    ciclo = {'symbol': 'frxEURUSD',
             'votes': {'favor': {'action': 'CALL'}}}
    (root / 'cycle-log.jsonl').write_text(json.dumps(ciclo) + '\n',
                                          encoding='utf-8')
    op = {'schema_version': 1, 'operation_id': 'op:%d' % CID,
          'conta': 'DEMO', 'symbol': 'frxEURUSD', 'direction': 'CALL',
          'decided_at': int(time.time()) - 60, 'result': 'win', 'profit': 0.9,
          'confidence': None, 'provenance': 'demo_verified',
          'code_hash': 'a'*40}
    nome = hashlib.sha256(('op:%d' % CID).encode('ascii')).hexdigest()
    (root / 'ops' / 'DEMO' / (nome + '.json')).write_text(
        json.dumps(op), encoding='utf-8')
    recibo = {'receipt': {'buy': {'contract_id': CID, 'buy_price': 1.0,
                                  'payout': 1.9}}}
    (root / 'evidence' / 'evidence-1.json').write_text(
        json.dumps(recibo), encoding='utf-8')
    return root


def _painel_local(root):
    app = FastAPI()
    add_painel_estatico(app, forex_root=str(root))
    return TestClient(app)


def test_relay_status_local_shape_e_fresco(tmp_path):
    cliente = _painel_local(_work_root(tmp_path))
    r = cliente.get('/api/forex/relay/status')
    assert r.status_code == 200
    assert r.headers.get('Cache-Control') == 'no-store'
    d = r.json()
    # mesmo shape da linha odt_status que a Vercel devolve
    assert d['estado_robo'] == 'operando' and d['conta'] == 'DEMO'
    assert d['par'] == 'frxEURUSD'
    assert d['agentes'] == {'favor': 'CALL'}
    assert d['stats_dia']['wins_dia'] == 1
    assert d['stats_dia']['wins_total'] == 4
    assert type(d['ts_epoch']) is int


def test_relay_trades_local_espelho_real(tmp_path):
    cliente = _painel_local(_work_root(tmp_path))
    r = cliente.get('/api/forex/relay/trades?limit=50')
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 1
    row = rows[0]
    # shape odt_trades que o adaptRelayTrades consome
    assert row['contract_id'] == CID
    assert row['symbol'] == 'frxEURUSD' and row['direction'] == 'CALL'
    assert row['resultado'] == 'win'
    assert type(row['ts_epoch']) is int
    # stake/payout REAIS do recibo local
    assert row['stake'] == 1.0 and row['payout'] == 1.9
    # lucro NAO trafega (regra do relay)
    assert 'profit' not in row


def test_relay_trades_local_vazio_honesto(tmp_path):
    root = tmp_path / 'work'
    root.mkdir()
    cliente = _painel_local(root)
    r = cliente.get('/api/forex/relay/trades')
    assert r.status_code == 200 and r.json() == []


def test_history_local_sem_db_le_espelho(tmp_path):
    # v22x351 (Driver 23/11, prova em 3102): sem o sqlite legado o
    # historico vem do ESPELHO real (200), nunca 503 falso.
    root = _work_root(tmp_path)
    cliente = _painel_local(root)
    r = cliente.get('/api/forex/history')
    assert r.status_code == 200
    d = r.json()
    assert d['source'] == 'local_mirror_history'
    assert d['restored'] is False and d['read_only'] is True
    assert d['conta'] == 'DEMO'
    assert len(d['operations']) == 1
    op = d['operations'][0]
    assert op['operation_id'] == 'op:%d' % CID
    assert op['symbol'] == 'frxEURUSD' and op['result'] == 'win'
    assert op['profit'] == 0.9
    assert d['settlement_event_count'] == 1 and d['truncated'] is False


def test_history_local_sem_db_sem_espelho_200_vazio_honesto(tmp_path):
    root = tmp_path / 'work'
    root.mkdir()
    cliente = _painel_local(root)
    r = cliente.get('/api/forex/history')
    assert r.status_code == 200
    d = r.json()
    assert d['source'] == 'local_mirror_history'
    assert d['operations'] == [] and d['settlement_event_count'] == 0


def test_continuo_local_nao_proxa_upstream(tmp_path):
    # transport que SEMPRE 500: se a rota proxasse, seria 503 do proxy;
    # com forex_root ela responde do arquivo local (200 ou 503 local,
    # nunca o corpo do upstream).
    async def _boom(scope, receive, send):
        from fastapi.responses import JSONResponse
        resp = JSONResponse({'detail': 'upstream-marcador'}, status_code=500)
        await resp(scope, receive, send)
    root = _work_root(tmp_path)
    app = FastAPI()
    add_painel_estatico(app, forex_root=str(root),
                        transport=httpx.ASGITransport(app=_boom))
    cliente = TestClient(app)
    r = cliente.get('/api/continuo/status?symbol=frxEURUSD')
    assert r.status_code in (200, 503)
    assert r.json().get('detail') != 'upstream-marcador'
    assert 'cont' in r.text.lower() or 'continuo' in r.text.lower() or r.status_code == 200


def test_sem_forex_root_rotas_relay_404(tmp_path):
    # default OFF: sem forex_root as rotas locais NAO existem
    app = FastAPI()
    add_painel_estatico(app, transport=httpx.ASGITransport(app=FastAPI()))
    cliente = TestClient(app)
    assert cliente.get('/api/forex/relay/status').status_code == 404
    assert cliente.get('/api/forex/relay/trades').status_code == 404


class TestPararTudoLocal:
    """v22x351 (decisão registrada): PARAR TUDO do app local grava o
    STOP_DONO DIRETO no work_root; RETOMAR remove. Sem ponte."""

    def test_stop_grava_stop_dono_direto(self, tmp_path):
        root = _work_root(tmp_path)
        cliente = _painel_local(root)
        r = cliente.post('/api/forex/stop')
        assert r.status_code == 200
        d = r.json()
        assert d['stopped'] is True and d['ack'] is True
        assert d['persistent_kill'] is True
        assert d['stop_file_written'] is True
        assert (root / 'STOP_DONO').is_file()

    def test_resume_remove_stop_dono_idempotente(self, tmp_path):
        root = _work_root(tmp_path)
        cliente = _painel_local(root)
        cliente.post('/api/forex/stop')
        r = cliente.post('/api/forex/resume')
        assert r.status_code == 200 and r.json()['resumed'] is True
        assert not (root / 'STOP_DONO').exists()
        # idempotente: ja ausente = resumed true
        r2 = cliente.post('/api/forex/resume')
        assert r2.status_code == 200 and r2.json()['resumed'] is True

    def test_stop_falha_escrita_503_sem_ack_falso(self, tmp_path):
        root = tmp_path / 'inexistente'  # work_root nao existe
        cliente = _painel_local(root)
        r = cliente.post('/api/forex/stop')
        assert r.status_code == 503
        d = r.json()
        assert d['stopped'] is False and d['ack'] is False
        assert d['error'] == 'stop_file_write_failed'

    def test_sem_forex_root_mantem_comportamento_antigo(self, tmp_path):
        # default OFF: sem forex_root, stop sem bridge segue 503 flag OFF
        app = FastAPI()
        add_painel_estatico(app,
                            transport=httpx.ASGITransport(app=FastAPI()))
        cliente = TestClient(app)
        r = cliente.post('/api/forex/stop')
        assert r.status_code == 503
        assert 'flag OFF' in r.json()['detail']
