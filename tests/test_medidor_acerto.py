"""Testes do medidor de acerto (padrao dos tests existentes com DB fake)."""
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
from engine.storage.medidor_acerto import MedidorAcerto
from engine.api.continuo_readonly import create_app


SCHEMA_VIVO = Path(__file__).parent / 'fixtures' / 'omni_live_schema.sql'


def _db_com_dados(tmp_path):
    """Cria DB fake a partir do DDL VIVO do omni.db (tests/fixtures/omni_live_schema.sql).

    Fixture nasce do schema real: se o medidor ler coluna/tabela que nao
    existe no banco vivo, o teste quebra na hora (drift = falha alta).
    """
    from datetime import datetime, timezone
    from engine.storage.medidor_acerto import MEDIDOR_ACERTOS_DDL
    db = tmp_path / 'test.db'
    conn = sqlite3.connect(str(db))
    
    # Schema vivo (tabelas + triggers) + tabela propria do medidor
    conn.executescript(SCHEMA_VIVO.read_text(encoding='utf-8'))
    conn.execute(MEDIDOR_ACERTOS_DDL)
    
    # Dados de teste: wins e losses por diferentes segmentos (horas UTC reais)
    def _epoch(hora):
        return int(datetime(2023, 11, 14, hora, 0, tzinfo=timezone.utc).timestamp())
    
    test_data = [
        ('win1', 'frxEURUSD', 'CALL', '1.50', _epoch(9)),   # win as 09:00 UTC
        ('loss1', 'frxEURUSD', 'PUT', '1.48', _epoch(10)),  # loss as 10:00 UTC
        ('win2', 'frxGBPUSD', 'CALL', '1.30', _epoch(12)),  # win as 12:00 UTC
        ('loss2', 'frxGBPUSD', 'PUT', '1.28', _epoch(15)),  # loss as 15:00 UTC
        ('win3', 'frxEURUSD', 'CALL', '1.52', _epoch(16)),  # win as 16:00 UTC
    ]
    
    for intent_id, par, direcao, preco, epoch in test_data:
        cur = conn.execute('INSERT INTO signals (symbol, epoch, regime, indicators, conta) VALUES (?, ?, ?, ?, ?)',
                           (par, epoch, 'teste', '{}', 'DEMO'))
        signal_id = cur.lastrowid
        cur = conn.execute('INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons, conta) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                           (signal_id, direcao, 0.95, 300, 1, 1.0, '[]', 'DEMO'))
        decision_id = cur.lastrowid
        conn.execute('INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state, settle_profit, settle_epoch) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (intent_id, 'demo', decision_id, 'test', float(preco), int(epoch * 1000), 'settled', '1.0' if 'win' in intent_id else '-1.0', int(epoch)))
    
    conn.commit()
    conn.close()
    return db


def test_medidor_computa_segmentos_corretamente(tmp_path):
    """Testa que o medidor computa corretamente por segmento."""
    db_path = _db_com_dados(tmp_path)
    medidor = MedidorAcerto(str(db_path))
    
    # Computa acertos
    medidor.computar_acertos_episodio('episodio_teste_1')
    
    # Verifica agregados por segmento
    resultados = medidor.obter_agregados_por_segmento()
    
    # Deve ter 3 segmentos distintos (EURUSD-09-CALL, EURUSD-10-PUT, GBPUSD-12-CALL, GBPUSD-15-PUT, EURUSD-16-CALL)
    assert len(resultados) >= 3
    
    # Verifica se tem resultado para EURUSD as 09:00 CALL (1 acerto)
    eur_usd_09_call = [r for r in resultados if r['par'] == 'frxEURUSD' and r['hora'] == 9 and r['direcao'] == 'CALL']
    assert len(eur_usd_09_call) == 1
    assert eur_usd_09_call[0]['acertos'] == 1
    assert eur_usd_09_call[0]['erros'] == 0
    assert eur_usd_09_call[0]['ev_total'] == 1.0


def test_medidor_segmento_sem_amostra(tmp_path):
    """Testa comportamento quando nao ha amostra para o segmento."""
    db_path = _db_com_dados(tmp_path)
    medidor = MedidorAcerto(str(db_path))
    
    # Computa acertos
    medidor.computar_acertos_episodio('episodio_teste_1')
    
    # Tenta obter agregados para segmento inexistente
    resultados = medidor.obter_agregados_por_segmento(par='frxJPYUSD', hora=2, direcao='CALL')
    
    # Deve retornar lista vazia
    assert len(resultados) == 0


def test_medidor_rota_api(tmp_path):
    """Testa a rota de API readonly."""
    app = create_app(database_path=str(_db_com_dados(tmp_path)))
    client = TestClient(app)
    
    # Testa rota API
    response = client.get('/continuo/medidor-acerto')
    assert response.status_code == 200
    
    data = response.json()
    assert 'segmentos' in data
    assert len(data['segmentos']) >= 1


def test_medidor_db_inexistente():
    """Testa comportamento com DB inexistente (fail-closed)."""
    # Deve falhar ao criar o medidor
    try:
        medidor = MedidorAcerto('/caminho/inexistente.db')
        assert False, "Deveria ter falhado com DB inexistente"
    except ValueError as e:
        assert str(e) == 'database_required'


def test_medidor_invalid_profit_ignorado(tmp_path):
    """Testa que profit invalido e ignorado."""
    db_path = _db_com_dados(tmp_path)
    conn = sqlite3.connect(str(db_path))
    
    # Adiciona intent com profit invalido
    conn.execute('INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state, settle_profit, settle_epoch) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                ('invalid_profit', 'demo', 1, 'test', 1.50, 1700000000, 'settled', 'invalid_value', 1700000000))
    
    conn.commit()
    conn.close()
    
    medidor = MedidorAcerto(str(db_path))
    
    # Deve computar apenas os validos
    medidor.computar_acertos_episodio('episodio_teste_1')
    
    resultados = medidor.obter_agregados_por_segmento()
    # Ainda deve ter os 3 segmentos originais (invalido foi ignorado)
    assert len(resultados) >= 3
