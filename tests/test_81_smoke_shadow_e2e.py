from test_10_orquestrador import CANDLE_NOW
"""Teste de fumaça ponta a ponta em SOMBRA (offline, sem rede, sem ordens reais).

Cria banco SQLite temporário com candles SINTÉTICOS (marcados como sintéticos)
para R_100 (binário) e XYZ1 (crypto, desligado por padrão), roda alguns ciclos
do Orchestrator em modo OBSERVE com executor que falha se chamado, e verifica:
(1) nenhum order/ordem real criado;
(2) journal tem dl_structure, dl_confidence, dl_decision para o domínio binário;
(3) crypto não produz nada com a flag off;
(4) rotas /api/shadow/structure, /api/shadow/confidence, /api/shadow/validation
    e /relatorio-8h (chamando as funções de engine/api/main.py com _db monkeypatched)
    retornam dados só do domínio correto;
(5) relatório contém SOMBRA/DEMO e marca "NÃO CALIBRADO".
"""

import asyncio
import json
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from engine.api import main as api_main
from engine.models import Candidate, Direction, Mode, Vote
from engine.orchestrator import Orchestrator
from engine.storage.db import SCHEMA_PATH


# ========== FIXTURES E HELPERS ==========

def _create_synthetic_db() -> sqlite3.Connection:
    """Cria banco em memória com schema completo e candles sintéticos."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    return conn


def _insert_synthetic_candles(conn: sqlite3.Connection, symbol: str, count: int = 80, base_epoch: int = 1_800_000_000):
    """Insere candles sintéticos para um símbolo (marcados como sintéticos via epoch)."""
    for i in range(count):
        close = 100 + i * 0.1
        epoch = base_epoch + i * 60
        conn.execute(
            "INSERT INTO candles(symbol,granularity_s,epoch,open,high,low,close) VALUES(?,?,?,?,?,?,?)",
            (symbol, 60, epoch, close - 0.05, close + 0.15, close - 0.1, close)
        )
    conn.commit()


def _insert_regime_stats(conn: sqlite3.Connection, symbol: str, regime: str = "trend"):
    """Insere estatísticas de regime para permitir aprovação numérica."""
    conn.execute(
        "INSERT INTO stats_regime_hour(symbol,regime,hour_utc,samples,wins) VALUES(?,?,?,?,?)",
        (symbol, regime, 0, 100, 75)
    )
    conn.commit()


class FailingExecutor:
    """Executor que falha se chamado (para modo OBSERVE)."""
    
    async def execute(self, decision):
        raise AssertionError("executor não deve ser chamado em OBSERVE")
    
    async def wait_result(self, order):
        raise AssertionError("executor não deve ser chamado em OBSERVE")


class FakeAgent:
    """Agente fake que sempre aprova com alta confiança."""
    name = "analyst"
    
    async def analyze(self, candidate, context):
        return Vote(self.name, True, 0.95, "sinal consistente")


def _setup_db_with_synthetic_data(tmp_path: Path) -> sqlite3.Connection:
    """Configura banco com dados sintéticos para R_100 e XYZ1."""
    conn = _create_synthetic_db()
    
    # R_100 (binário) - 80 candles sintéticos
    _insert_synthetic_candles(conn, "R_100", count=80, base_epoch=1_800_000_000)
    _insert_regime_stats(conn, "R_100", "trend")
    
    # XYZ1 (crypto) - 80 candles sintéticos (mas crypto desligado por padrão)
    _insert_synthetic_candles(conn, "XYZ1", count=80, base_epoch=2_000_000_000)
    _insert_regime_stats(conn, "XYZ1", "trend")
    
    # Estado do motor: running = 1
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()
    
    return conn


# ========== TESTES ==========

@pytest.mark.asyncio
async def test_smoke_shadow_e2e_no_real_orders(tmp_path):
    """(1) Nenhum order/ordem real criado em modo OBSERVE."""
    conn = _setup_db_with_synthetic_data(tmp_path)
    
    orchestrator = Orchestrator(
        Mode.OBSERVE,
        clock=CANDLE_NOW, conn=conn,
        symbols=["R_100", "XYZ1"],  # Ambos fornecidos, mas crypto será filtrado
        agents=[FakeAgent()],
        executor=FailingExecutor(),
        payout_provider=lambda symbol: 0.9,
        market_domain="binary",  # Apenas binário ativo
    )
    
    # Roda 2 ciclos
    await orchestrator.run_cycle()
    await orchestrator.run_cycle()
    
    # Verifica: nenhuma ordem real na tabela orders
    orders_count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    assert orders_count == 0, f"Esperava 0 ordens reais, encontrou {orders_count}"
    
    # XYZ1 (crypto, flag off) nunca vira sinal nem decisao no modo binario
    assert conn.execute("SELECT COUNT(*) FROM signals WHERE symbol='XYZ1'").fetchone()[0] == 0
    # Decisoes aprovadas em OBSERVE sao so candidatas (sem ordem): o executor falha se chamado
    
    conn.close()


@pytest.mark.asyncio
async def test_smoke_shadow_e2e_journal_has_dl_entries_binary(tmp_path):
    """(2) Journal tem dl_structure, dl_confidence, dl_decision para domínio binário."""
    conn = _setup_db_with_synthetic_data(tmp_path)
    
    orchestrator = Orchestrator(
        Mode.OBSERVE,
        clock=CANDLE_NOW, conn=conn,
        symbols=["R_100"],
        agents=[FakeAgent()],
        executor=FailingExecutor(),
        payout_provider=lambda symbol: 0.9,
        market_domain="binary",
    )
    
    # Roda 2 ciclos
    await orchestrator.run_cycle()
    await orchestrator.run_cycle()
    
    # Verifica dl_structure para R_100
    dl_structure = conn.execute(
        "SELECT COUNT(*) FROM journal WHERE kind='dl_structure' AND json_extract(payload, '$.symbol')='R_100'"
    ).fetchone()[0]
    assert dl_structure >= 2, f"Esperava pelo menos 2 dl_structure para R_100, encontrou {dl_structure}"
    
    # Verifica dl_confidence para domínio binary
    dl_confidence = conn.execute(
        "SELECT COUNT(*) FROM journal WHERE kind='dl_confidence' AND json_extract(payload, '$.domain')='binary'"
    ).fetchone()[0]
    assert dl_confidence >= 2, f"Esperava pelo menos 2 dl_confidence para binary, encontrou {dl_confidence}"
    
    # Verifica dl_decision para domínio binary
    dl_decision = conn.execute(
        "SELECT COUNT(*) FROM journal WHERE kind='dl_decision' AND json_extract(payload, '$.domain')='binary'"
    ).fetchone()[0]
    assert dl_decision >= 2, f"Esperava pelo menos 2 dl_decision para binary, encontrou {dl_decision}"
    
    # Verifica conteúdo do dl_confidence
    conf_rows = conn.execute(
        "SELECT payload FROM journal WHERE kind='dl_confidence' AND json_extract(payload, '$.domain')='binary'"
    ).fetchall()
    for row in conf_rows:
        payload = json.loads(row[0])
        assert payload["domain"] == "binary"
        assert "score" in payload
        assert "calibrated" in payload
        assert "componentes" in payload
        assert "razoes" in payload
    
    # Verifica conteúdo do dl_decision
    dec_rows = conn.execute(
        "SELECT payload FROM journal WHERE kind='dl_decision' AND json_extract(payload, '$.domain')='binary'"
    ).fetchall()
    for row in dec_rows:
        payload = json.loads(row[0])
        assert payload["domain"] == "binary"
        assert payload["symbol"] == "R_100"
        assert "final_result" in payload
        assert "stages_executed" in payload
    
    conn.close()


@pytest.mark.asyncio
async def test_smoke_shadow_e2e_crypto_produces_nothing_when_off(tmp_path):
    """(3) Crypto não produz nada com a flag off (market_domain=binary)."""
    conn = _setup_db_with_synthetic_data(tmp_path)
    
    orchestrator = Orchestrator(
        Mode.OBSERVE,
        clock=CANDLE_NOW, conn=conn,
        symbols=["R_100", "XYZ1"],
        agents=[FakeAgent()],
        executor=FailingExecutor(),
        payout_provider=lambda symbol: 0.9,
        market_domain="binary",  # Crypto desligado
    )
    
    # Roda 2 ciclos
    await orchestrator.run_cycle()
    await orchestrator.run_cycle()
    
    # Verifica: nenhum dl_structure para XYZ1 (crypto)
    dl_structure_crypto = conn.execute(
        "SELECT COUNT(*) FROM journal WHERE kind='dl_structure' AND json_extract(payload, '$.symbol')='XYZ1'"
    ).fetchone()[0]
    assert dl_structure_crypto == 0, f"Esperava 0 dl_structure para XYZ1 (crypto off), encontrou {dl_structure_crypto}"
    
    # Verifica: nenhum dl_confidence para domínio crypto
    dl_confidence_crypto = conn.execute(
        "SELECT COUNT(*) FROM journal WHERE kind='dl_confidence' AND json_extract(payload, '$.domain')='crypto'"
    ).fetchone()[0]
    assert dl_confidence_crypto == 0, f"Esperava 0 dl_confidence para crypto, encontrou {dl_confidence_crypto}"
    
    # Verifica: nenhum dl_decision para domínio crypto
    dl_decision_crypto = conn.execute(
        "SELECT COUNT(*) FROM journal WHERE kind='dl_decision' AND json_extract(payload, '$.domain')='crypto'"
    ).fetchone()[0]
    assert dl_decision_crypto == 0, f"Esperava 0 dl_decision para crypto, encontrou {dl_decision_crypto}"
    
    # Verifica: nenhum sinal gerado para XYZ1
    assert conn.execute("SELECT COUNT(*) FROM signals WHERE symbol='XYZ1'").fetchone()[0] == 0
    
    conn.close()


def _monkeypatch_db(monkeypatch, conn):
    """Monkeypatch das funções _db do módulo api_main e reporting."""
    monkeypatch.setattr(api_main, "_db", lambda: conn)
    import engine.reporting as reporting_module
    # Fix timestamp para determinismo
    NOW_MS = 2_000_000_000_000
    monkeypatch.setattr(reporting_module, "_now_ms", lambda now=None: NOW_MS)


@pytest.mark.asyncio
async def test_smoke_shadow_e2e_api_shadow_structure_binary_only(monkeypatch, tmp_path):
    """(4) /api/shadow/structure retorna dados só do domínio correto (binary)."""
    conn = _setup_db_with_synthetic_data(tmp_path)
    
    # Insere dl_structure para R_100 (binary) e XYZ1 (crypto)
    for i, (sym, epoch) in enumerate([("R_100", 1_800_000_060), ("R_100", 1_800_000_120), ("XYZ1", 2_000_000_060)]):
        conn.execute(
            "INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)",
            (1_000_000_000 + i, "dl_structure", json.dumps({
                "symbol": sym, "epoch": epoch,
                "pivots_count": 2 + i, "fvgs_count": 1, "breaks_count": 0,
                "dashboard": []
            }))
        )
    conn.commit()
    
    _monkeypatch_db(monkeypatch, conn)
    
    # Chama shadow_structure para R_100 (binary)
    result = api_main.shadow_structure("R_100")
    assert result["symbol"] == "R_100"
    assert result["epoch"] == 1_800_000_120  # Mais recente
    assert result["pivots_count"] == 3  # 2 + 1 (i=1)
    
    # Chama shadow_structure para XYZ1 (crypto) - deve retornar mensagem de sem dados
    # porque o símbolo não é do domínio binary (que é o padrão)
    result_crypto = api_main.shadow_structure("XYZ1")
    assert "message" in result_crypto
    try:
        api_main.shadow_structure("XYZ1", "crypto")
        assert False
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 422
    
    conn.close()


@pytest.mark.asyncio
async def test_smoke_shadow_e2e_api_shadow_confidence_binary_only(monkeypatch, tmp_path):
    """(4) /api/shadow/confidence retorna dados só do domínio binary."""
    conn = _setup_db_with_synthetic_data(tmp_path)
    
    # Insere dl_confidence para binary e crypto
    for i, domain in enumerate(["binary", "binary"]):
        conn.execute(
            "INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)",
            (1_000_000_000 + i, "dl_confidence", json.dumps({
                "decision_id": i + 1,
                "score": 60 + i * 10,
                "componentes": {},
                "razoes": [],
                "domain": domain,
                "calibrated": False,
            }))
        )
    conn.commit()
    
    _monkeypatch_db(monkeypatch, conn)
    
    # Chama shadow_confidence para binary (padrão)
    result_binary = api_main.shadow_confidence("binary")
    assert len(result_binary["entries"]) == 2
    assert all(e["domain"] == "binary" for e in result_binary["entries"])
    assert [e["score"] for e in result_binary["entries"]] == [70, 60]  # Mais recente primeiro
    
    # Dominio fora do binario nao existe mais: nada volta
    assert api_main.shadow_confidence("crypto")["entries"] == []
    
    conn.close()


@pytest.mark.asyncio
async def test_smoke_shadow_e2e_api_shadow_validation_binary_only(monkeypatch, tmp_path):
    """(4) /api/shadow/validation retorna dados separados por modo."""
    conn = _setup_db_with_synthetic_data(tmp_path)
    
    # Insere dados mínimos para validação (dl_confidence + orders + results)
    # Binary: 5 decisões com outcome
    for i in range(5):
        decision_id = i + 1
        contract_id = 1000 + i
        epoch = 1_800_000_000 + i * 60
        
        conn.execute(
            "INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)",
            (epoch * 1000, "dl_confidence", json.dumps({
                "decision_id": decision_id, "score": 60, "domain": "binary",
                "componentes": {}, "razoes": [], "calibrated": False
            }))
        )
        conn.execute(
            "INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(?,?,?,?,?,?)",
            (decision_id, contract_id, 1.0, epoch, 60, "won" if i % 2 == 0 else "lost")
        )
        conn.execute(
            "INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)",
            (epoch * 1000, "result", json.dumps({
                "contract_id": contract_id, "won": i % 2 == 0, "epoch_close": epoch + 60
            }))
        )
    
    conn.commit()
    
    _monkeypatch_db(monkeypatch, conn)
    
    # Chama shadow_validation
    result = api_main.shadow_validation()
    
    assert "binary" in result
    assert "crypto" not in result
    
    # Binary deve ter dados
    assert result["binary"]["total_decisions"] == 5
    assert result["binary"]["with_outcome"] == 5
    assert result["binary"]["calibrated"] is False  # min_test_samples=100 default
    
    # Verifica que os modos não se misturam
    assert result["binary"]["mode"] == "binary"
    
    conn.close()


@pytest.mark.asyncio
async def test_smoke_shadow_e2e_relatorio_8h_contains_sombra_demo_nao_calibrado(monkeypatch, tmp_path):
    """(5) Relatório contém SOMBRA/DEMO e marca 'NÃO CALIBRADO'."""
    conn = _setup_db_with_synthetic_data(tmp_path)
    
    # Insere dados mínimos para gerar relatório com dados
    now_epoch = 2_000_000_000
    now_ms = now_epoch * 1000
    
    # 1 sinal/decisão binary
    signal_id = conn.execute(
        "INSERT INTO signals(symbol,epoch,regime,indicators) VALUES(?,?,?,?)",
        ("R_100", now_epoch - 100, "trend", "{}")
    ).lastrowid
    decision_id = conn.execute(
        "INSERT INTO decisions(signal_id,direction,payout,duration_s,approved,stake,reasons) VALUES(?,?,?,?,?,?,?)",
        (signal_id, "CALL", 0.9, 60, 0, 0.0, json.dumps(["critérios não atingidos"]))
    ).lastrowid
    contract_id = 5000
    conn.execute(
        "INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) VALUES(?,?,?,?,?,?)",
        (decision_id, contract_id, 1.0, now_epoch, 60, "open")
    )
    
    # dl_decision
    conn.execute(
        "INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)",
        (now_ms, "dl_decision", json.dumps({
            "decision_id": decision_id, "signal_id": signal_id, "cycle_id": 1,
            "domain": "binary", "symbol": "R_100", "mode": "observe",
            "final_result": "skipped", "stages_executed": ["sinal", "pre_condicoes"],
            "cuts": [], "votes_summary": [],
            "human_text": "Teste"
        }))
    )
    
    # dl_confidence
    conn.execute(
        "INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)",
        (now_ms, "dl_confidence", json.dumps({
            "decision_id": decision_id, "score": 65, "domain": "binary",
            "componentes": {}, "razoes": [], "calibrated": False
        }))
    )
    
    # dl_structure
    conn.execute(
        "INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)",
        (now_ms, "dl_structure", json.dumps({
            "symbol": "R_100", "epoch": now_epoch,
            "pivots_count": 2, "fvgs_count": 1, "breaks_count": 0,
            "dashboard": []
        }))
    )
    
    conn.commit()
    
    _monkeypatch_db(monkeypatch, conn)
    
    # Chama relatorio_8h
    result = api_main.relatorio_8h(hours=8)
    
    assert "report" in result
    assert result["mode"] == "shadow/demo"
    assert result["hours"] == 8
    
    report_text = result["report"]
    
    # Verifica SOMBRA/DEMO
    assert "SOMBRA/DEMO" in report_text, f"Relatório deve conter 'SOMBRA/DEMO': {report_text}"
    
    # Verifica NÃO CALIBRADO (ou não calibrado)
    assert "NÃO CALIBRADO" in report_text or "não calibrado" in report_text.lower(), \
        f"Relatório deve marcar 'NÃO CALIBRADO': {report_text}"
    
    # Verifica seção BINÁRIO
    assert "[BINÁRIO]" in report_text
    
    # Sem secao CRIPTO (so binario)
    assert "[CRIPTO]" not in report_text
    
    conn.close()


@pytest.mark.asyncio
async def test_smoke_shadow_e2e_full_integration(tmp_path):
    """Teste de integração completo: roda orchestrator e verifica API."""
    conn = _setup_db_with_synthetic_data(tmp_path)
    
    orchestrator = Orchestrator(
        Mode.OBSERVE,
        clock=CANDLE_NOW, conn=conn,
        symbols=["R_100"],
        agents=[FakeAgent()],
        executor=FailingExecutor(),
        payout_provider=lambda symbol: 0.9,
        market_domain="binary",
    )
    
    # Roda 3 ciclos
    for _ in range(3):
        await orchestrator.run_cycle()
    
    # Verifica journal tem dados
    dl_structure = conn.execute(
        "SELECT COUNT(*) FROM journal WHERE kind='dl_structure'"
    ).fetchone()[0]
    assert dl_structure >= 3
    
    dl_confidence = conn.execute(
        "SELECT COUNT(*) FROM journal WHERE kind='dl_confidence'"
    ).fetchone()[0]
    assert dl_confidence >= 3
    
    dl_decision = conn.execute(
        "SELECT COUNT(*) FROM journal WHERE kind='dl_decision'"
    ).fetchone()[0]
    assert dl_decision >= 3
    
    # Verifica orders vazias
    orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    assert orders == 0
    
    # Verifica signals e decisions criados (para registro)
    signals = conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
    assert signals >= 3
    
    decisions = conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]
    assert decisions >= 3
    
    # Monkeypatch API
    import engine.reporting as reporting_module
    NOW_MS = 2_000_000_000_000
    
    def mock_db():
        return conn
    
    def mock_now_ms(now=None):
        import time as _t
        return int(_t.time() * 1000) + 5000  # journal usa o relogio real
    
    import engine.api.main as api_main
    original_db = api_main._db
    api_main._db = mock_db
    original_now = reporting_module._now_ms
    reporting_module._now_ms = mock_now_ms
    
    try:
        # Testa endpoints
        struct = api_main.shadow_structure("R_100")
        assert struct["symbol"] == "R_100"
        assert "epoch" in struct  # tendencia sintetica monotona pode ter 0 pivos
        
        conf = api_main.shadow_confidence("binary")
        assert len(conf["entries"]) >= 3
        assert all(e["domain"] == "binary" for e in conf["entries"])
        
        val = api_main.shadow_validation()
        assert "binary" in val
        assert val["binary"]["calibrated"] is False
        
        report = api_main.relatorio_8h(hours=8)
        assert report["mode"] == "shadow/demo"
        assert "SOMBRA/DEMO" in report["report"]
        assert "NÃO CALIBRADO" in report["report"] or "não calibrado" in report["report"].lower()
    finally:
        api_main._db = original_db
        reporting_module._now_ms = original_now
    
    conn.close()


# ========== RUNNER ==========

if __name__ == "__main__":
    import sys
    import traceback
    
    # Executa testes manualmente
    tmp_path = Path(tempfile.mkdtemp())
    
    tests = [
        ("test_smoke_shadow_e2e_no_real_orders", test_smoke_shadow_e2e_no_real_orders),
        ("test_smoke_shadow_e2e_journal_has_dl_entries_binary", test_smoke_shadow_e2e_journal_has_dl_entries_binary),
        ("test_smoke_shadow_e2e_crypto_produces_nothing_when_off", test_smoke_shadow_e2e_crypto_produces_nothing_when_off),
        ("test_smoke_shadow_e2e_api_shadow_structure_binary_only", test_smoke_shadow_e2e_api_shadow_structure_binary_only),
        ("test_smoke_shadow_e2e_api_shadow_confidence_binary_only", test_smoke_shadow_e2e_api_shadow_confidence_binary_only),
        ("test_smoke_shadow_e2e_api_shadow_validation_binary_only", test_smoke_shadow_e2e_api_shadow_validation_binary_only),
        ("test_smoke_shadow_e2e_relatorio_8h_contains_sombra_demo_nao_calibrado", test_smoke_shadow_e2e_relatorio_8h_contains_sombra_demo_nao_calibrado),
        ("test_smoke_shadow_e2e_full_integration", test_smoke_shadow_e2e_full_integration),
    ]
    
    failed = 0
    for name, test_func in tests:
        try:
            # Cria event loop para testes async
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            # Mock monkeypatch para testes que precisam
            class MockMonkeyPatch:
                def setattr(self, obj, name, value):
                    setattr(obj, name, value)
            
            monkeypatch = MockMonkeyPatch()
            
            loop.run_until_complete(test_func(tmp_path, monkeypatch) if 'monkeypatch' in test_func.__code__.co_varnames else test_func(tmp_path))
            loop.close()
            print(f"✓ {name}")
        except Exception as e:
            print(f"✗ {name}: {e}")
            traceback.print_exc()
            failed += 1
    
    if failed == 0:
        print(f"\n✅ Todos os {len(tests)} testes passaram!")
        sys.exit(0)
    else:
        print(f"\n❌ {failed} de {len(tests)} testes falharam")
        sys.exit(1)
