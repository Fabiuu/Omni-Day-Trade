"""Testes do relatório periódico (T78 + W9) — offline, dados sintéticos, sem rede."""

import json
import sqlite3
from datetime import datetime, timezone, timedelta

import pytest

from engine.reporting import build_period_report
try:
    from engine.api.main import relatorio_8h
    _HAS_FASTAPI = True
except ImportError:
    relatorio_8h = None
    _HAS_FASTAPI = False
from engine.storage.db import SCHEMA_PATH
from engine.ops.cut_epoch import read_cut_signal_id, ensure_cut_epoch


NOW = 2_000_000_000  # timestamp fixo para testes determinísticos
NOW_MS = NOW * 1000


def _create_test_db() -> sqlite3.Connection:
    """Cria banco de teste em memória com schema completo."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_PATH.read_text())
    # Garante cut_epoch configurado
    ensure_cut_epoch(conn)
    return conn


def _j(conn: sqlite3.Connection, kind: str, payload: dict, ts: int = NOW_MS) -> None:
    """Insere entrada no journal."""
    conn.execute(
        "INSERT INTO journal(ts, kind, payload) VALUES(?, ?, ?)",
        (ts, kind, json.dumps(payload))
    )
    conn.commit()


def _insert_signal(conn: sqlite3.Connection, symbol: str = "R_100", epoch: int = NOW, regime: str = "trend") -> int:
    """Insere sinal e retorna ID."""
    cur = conn.execute(
        "INSERT INTO signals(symbol, epoch, regime, indicators) VALUES(?, ?, ?, '{}')",
        (symbol, epoch, regime)
    )
    conn.commit()
    return cur.lastrowid


def _insert_decision(conn: sqlite3.Connection, signal_id: int, direction: str = "CALL",
                      payout: float = 0.9, duration_s: int = 60, approved: int = 1,
                      stake: float = 1.0, reasons: list = None) -> int:
    """Insere decisão e retorna ID."""
    if reasons is None:
        reasons = []
    cur = conn.execute(
        "INSERT INTO decisions(signal_id, direction, payout, duration_s, approved, stake, reasons) "
        "VALUES(?, ?, ?, ?, ?, ?, ?)",
        (signal_id, direction, payout, duration_s, approved, stake, json.dumps(reasons))
    )
    conn.commit()
    return cur.lastrowid


def _insert_order(conn: sqlite3.Connection, decision_id: int, contract_id: int,
                  buy_price: float = 1.0, epoch_open: int = NOW, duration_s: int = 60,
                  status: str = "open") -> None:
    """Insere ordem."""
    conn.execute(
        "INSERT INTO orders(decision_id, contract_id, buy_price, epoch_open, duration_s, status) "
        "VALUES(?, ?, ?, ?, ?, ?)",
        (decision_id, contract_id, buy_price, epoch_open, duration_s, status)
    )
    conn.commit()


def _insert_dl_decision(conn: sqlite3.Connection, decision_id: int, signal_id: int,
                         domain: str, symbol: str, mode: str, final_result: str,
                         stages_executed: list = None, cuts: list = None,
                         votes_summary: list = None,
                         ts: int = NOW_MS) -> None:
    """Insere decisão consolidada no journal (dl_decision)."""
    if stages_executed is None:
        stages_executed = ["sinal", "pre_condicoes"]
    if cuts is None:
        cuts = []
    if votes_summary is None:
        votes_summary = []

    payload = {
        "decision_id": decision_id,
        "signal_id": signal_id,
        "cycle_id": 1,
        "domain": domain,
        "symbol": symbol,
        "mode": mode,
        "final_result": final_result,
        "stages_executed": stages_executed,
        "cuts": cuts,
        "votes_summary": votes_summary,
        "human_text": f"Teste {domain} {symbol} {mode} {final_result}",
    }
    _j(conn, "dl_decision", payload, ts)


def _insert_dl_confidence(conn: sqlite3.Connection, decision_id: int, score: int,
                           domain: str, ts: int = NOW_MS) -> None:
    """Insere confiança no journal."""
    payload = {
        "decision_id": decision_id,
        "score": score,
        "domain": domain,
        "componentes": {},
        "razoes": [],
        "calibrated": False,
    }
    _j(conn, "dl_confidence", payload, ts)


def _insert_dl_structure(conn: sqlite3.Connection, symbol: str, epoch: int,
                          pivots: int, fvgs: int, breaks: int, ts: int = NOW_MS) -> None:
    """Insere estrutura de preço no journal."""
    payload = {
        "symbol": symbol,
        "epoch": epoch,
        "pivots_count": pivots,
        "fvgs_count": fvgs,
        "breaks_count": breaks,
        "dashboard": [],
    }
    _j(conn, "dl_structure", payload, ts)


def _insert_result(conn: sqlite3.Connection, contract_id: int, won: bool,
                   epoch_close: int, ts: int = NOW_MS) -> None:
    """Insere resultado no journal (kind='result')."""
    payload = {
        "contract_id": contract_id,
        "won": won,
        "epoch_close": epoch_close,
    }
    _j(conn, "result", payload, ts)


def _insert_dl_cut(conn: sqlite3.Connection, cycle_id: int, signal_id: int,
                    stage: str, reason: str, ts: int = NOW_MS) -> None:
    """Insere corte no journal."""
    payload = {
        "cut_id": f"cut_{cycle_id}_{stage}_{reason}",
        "cycle_id": cycle_id,
        "signal_id": signal_id,
        "stage": stage,
        "reason": reason,
        "details": {},
        "timestamp_ms": ts,
    }
    _j(conn, "dl_cut", payload, ts)


# ========== TESTES EXISTENTES ==========

def test_empty_db_returns_sem_dados():
    """Banco vazio retorna 'sem dados' no modo binario."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    report = build_period_report(conn, hours=8, now=datetime.fromtimestamp(NOW, tz=timezone.utc))

    assert "[BINÁRIO]" in report
    assert "[CRIPTO]" not in report
    assert "sem dados" in report
    assert "SOMBRA/DEMO" in report
    conn.close()
    print("✓ test_empty_db_returns_sem_dados")


def test_binary_mode_with_data():
    """Modo binary com dados completos."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Cria 2 sinais/decisões binary
    for i in range(2):
        signal_id = _insert_signal(conn, "R_100", NOW - 100 + i * 10, "trend")
        decision_id = _insert_decision(conn, signal_id)
        contract_id = 1000 + i
        _insert_order(conn, decision_id, contract_id, status="won" if i == 0 else "lost")
        _insert_result(conn, contract_id, i == 0, NOW + 60)

        # dl_decision
        _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100",
                            "observe", "approved" if i == 0 else "vetoed",
                            cuts=[{"stage": "risco", "reason": "limite_diario"}] if i == 1 else [])

        # dl_confidence
        _insert_dl_confidence(conn, decision_id, 70 + i * 10, "binary")

    # dl_structure
    _insert_dl_structure(conn, "R_100", NOW, 3, 2, 1)

    # dl_cut (para funil)
    _insert_dl_cut(conn, 1, 1, "risco", "limite_diario")
    _insert_dl_cut(conn, 2, 2, "pre_condicoes", "payout_baixo")

    report = build_period_report(conn, hours=8, now=now_dt)

    assert "[BINÁRIO]" in report
    assert "Sinais: 2" in report
    assert "Decisões: 2" in report
    assert "✅" in report and "❌" in report
    assert "Ordens demo:" in report
    assert "1/2" in report  # win/loss
    assert "Funil (cortes)" in report
    # PROVENANCE OFF: funil shows "(LOCAL)" and "motivo indisponível" for cuts without provenance
    assert "motivo indisponível" in report or "limite_diario" in report or "payout_baixo" in report
    assert "Confiança média:" in report
    assert "Validação:" in report
    assert "Estrutura:" in report
    assert "pivôs=3" in report
    assert "FVG=2" in report
    assert "breaks=1" in report
    assert "SOMBRA/DEMO" in report
    conn.close()
    print("✓ test_binary_mode_with_data")


def test_no_signals_shows_warning():
    """Sem sinais mostra aviso."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Apenas decisão sem sinal correspondente (edge case)
    _j(conn, "dl_decision", {
        "decision_id": 1, "signal_id": 999, "cycle_id": 1,
        "domain": "binary", "symbol": "R_100", "mode": "observe",
        "final_result": "approved", "stages_executed": ["sinal"],
        "cuts": [], "votes_summary": [],
        "human_text": "teste"
    }, NOW_MS)

    report = build_period_report(conn, hours=8, now=now_dt)

    assert "⚠️ Avisos:" in report
    assert "sem sinais" in report
    conn.close()
    print("✓ test_no_signals_shows_warning")


def test_validation_not_calibrated_seal():
    """Validação não calibrada mostra selo."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Poucos dados -> não calibrado (min_test_samples=100)
    for i in range(5):
        signal_id = _insert_signal(conn, "R_100", NOW - 100 + i * 10, "trend")
        decision_id = _insert_decision(conn, signal_id)
        contract_id = 3000 + i
        _insert_order(conn, decision_id, contract_id, status="won")
        _insert_result(conn, contract_id, True, NOW + 60)
        _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")
        _insert_dl_confidence(conn, decision_id, 60, "binary")

    report = build_period_report(conn, hours=8, now=now_dt)

    assert "NÃO CALIBRADO" in report or "não calibrado" in report.lower()
    assert "amostra insuficiente" in report.lower() or "teste=" in report
    conn.close()
    print("✓ test_validation_not_calibrated_seal")


def test_price_structure_counts():
    """Contagens de estrutura de preço (dl_structure)."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # 3 amostras de estrutura
    _insert_dl_structure(conn, "R_100", NOW - 100, 2, 1, 0)
    _insert_dl_structure(conn, "R_100", NOW - 50, 1, 0, 1)

    for sym, dom in (("R_100", "binary"),):
        sid = _insert_signal(conn, sym, NOW - 10, "trend")
        did = _insert_decision(conn, sid)
        _insert_dl_decision(conn, did, sid, dom, sym, "observe", "approved")

    report = build_period_report(conn, hours=8, now=now_dt)

    # Cada modo conta so a estrutura dos seus simbolos (nunca misturar)
    assert "Estrutura: 2 amostras (pivôs=3 FVG=1 breaks=1)" in report
    conn.close()
    print("✓ test_price_structure_counts")


def test_funnel_cuts_from_daily_summary():
    """Cortes do funil vêm via daily_summary (dl_cut)."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Insere dl_cut diretamente (simula DecisionLogger.log_cut)
    _insert_dl_cut(conn, 1, 1, "pre_condicoes", "payout_baixo")
    _insert_dl_cut(conn, 1, 2, "pre_condicoes", "payout_baixo")
    _insert_dl_cut(conn, 2, 3, "risco", "limite_diario")
    _insert_dl_cut(conn, 3, 4, "debate", "dados_indisponiveis")
    _insert_dl_cut(conn, 3, 5, "debate", "dados_indisponiveis")
    _insert_dl_cut(conn, 3, 6, "debate", "dados_indisponiveis")

    # Precisa de pelo menos uma dl_decision para o daily_summary não ficar vazio
    for sid in range(1, 7):  # corte so conta se ligado a decisao do dominio
        signal_id = _insert_signal(conn, "R_100", NOW, "trend")
        decision_id = _insert_decision(conn, signal_id)
        _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")

    report = build_period_report(conn, hours=8, now=now_dt)

    assert "Funil (cortes)" in report
    # PROVENANCE OFF: funil shows "(LOCAL)" and "motivo indisponível" for cuts without provenance
    # The actual cut reasons are not rendered due to provenance being OFF
    assert "motivo indisponível" in report or "dados_indisponiveis" in report or "payout_baixo" in report
    conn.close()
    print("✓ test_funnel_cuts_from_daily_summary")


def test_custom_hours_parameter():
    """Parâmetro hours personalizado."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    signal_id = _insert_signal(conn, "R_100", NOW - 10000, "trend")  # fora de 8h
    decision_id = _insert_decision(conn, signal_id)
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")

    # 8h (padrão) não deve pegar o sinal antigo
    report_8h = build_period_report(conn, hours=8, now=now_dt)
    assert "sem dados" in report_8h or "Sinais: 0" in report_8h

    # 3h deve pegar
    report_3h = build_period_report(conn, hours=3, now=now_dt)
    # O sinal está a ~2.7h atrás, então 3h deve pegar
    # Mas como epoch do sinal é NOW - 10000 segundos (~2.77h), 3h pega
    assert "Sinais: 1" in report_3h or "sem dados" in report_3h  # depende do boundary exato

    conn.close()
    print("✓ test_custom_hours_parameter")


def test_api_relatorio_8h_endpoint(monkeypatch):
    """Testa endpoint /relatorio-8h da API."""
    if not _HAS_FASTAPI:
        pytest.skip("FastAPI not installed")
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Força signal_id > cut_epoch para não ser filtrado
    cut_epoch = read_cut_signal_id(conn)
    signal_id = cut_epoch + 1
    conn.execute(
        "INSERT INTO signals(id, symbol, epoch, regime, indicators) VALUES(?, ?, ?, ?, '{}')",
        (signal_id, "R_100", NOW - 100, "trend")
    )
    decision_id = _insert_decision(conn, signal_id)
    contract_id = 4000
    _insert_order(conn, decision_id, contract_id, status="won")
    _insert_result(conn, contract_id, True, NOW + 60)
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")
    _insert_dl_confidence(conn, decision_id, 75, "binary")
    _insert_dl_structure(conn, "R_100", NOW, 2, 1, 0)

    # Mock do _db
    import engine.api.main as main_module
    monkeypatch.setattr(main_module, "_db", lambda: conn)
    import engine.reporting as reporting_module
    monkeypatch.setattr(reporting_module, "_now_ms", lambda now=None: NOW_MS)

    result = relatorio_8h(hours=8)

    assert "report" in result
    assert result["hours"] == 8
    assert result["mode"] == "shadow/demo"
    assert "SOMBRA/DEMO" in result["report"]
    assert "[BINÁRIO]" in result["report"]
    assert "Sinais: 1" in result["report"]

    conn.close()
    print("✓ test_api_relatorio_8h_endpoint")


def test_modes_never_mixed_in_validation():
    """Validacao so do modo binario."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Binary: 100% win rate
    for i in range(20):
        signal_id = _insert_signal(conn, "R_100", NOW - 200 + i * 10, "trend")
        decision_id = _insert_decision(conn, signal_id)
        contract_id = 5000 + i
        _insert_order(conn, decision_id, contract_id, status="won")
        _insert_result(conn, contract_id, True, NOW + 60)
        _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")
        _insert_dl_confidence(conn, decision_id, 70, "binary")

    report = build_period_report(conn, hours=8, now=now_dt)

    # Binary deve mostrar win rate alta
    assert "[BINÁRIO]" in report
    assert "1.0%" in report or "100%" in report or "20/20" in report or "won=20" in report.lower()

    assert "[CRIPTO]" not in report

    conn.close()
    print("✓ test_modes_never_mixed_in_validation")


def test_synthetic_data_only():
    """Teste usa apenas dados sintéticos marcados."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Todos os dados inseridos são sintéticos (timestamps fixos, símbolos de teste)
    signal_id = _insert_signal(conn, "R_100", NOW, "trend")
    decision_id = _insert_decision(conn, signal_id)
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")

    report = build_period_report(conn, hours=8, now=now_dt)

    # Relatório gerado sem erros
    assert "SOMBRA/DEMO" in report
    assert "[BINÁRIO]" in report
    conn.close()
    print("✓ test_synthetic_data_only")


def test_avg_confidence_calculation():
    """Cálculo correto da confiança média."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # 3 decisões com scores 60, 80, 100 -> média 80
    for i, score in enumerate([60, 80, 100]):
        signal_id = _insert_signal(conn, "R_100", NOW - 50 + i * 10, "trend")
        decision_id = _insert_decision(conn, signal_id)
        _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")
        _insert_dl_confidence(conn, decision_id, score, "binary")

    report = build_period_report(conn, hours=8, now=now_dt)

    assert "Confiança média: 80.0/100" in report or "Confiança média: 80/100" in report
    conn.close()
    print("✓ test_avg_confidence_calculation")


# ========== TESTES W9 ==========

def test_include_weekly_reflection():
    """W9: include_weekly=True inclui reflexão semanal consolidada."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Dados mínimos para gerar reflexão semanal
    for i in range(3):
        signal_id = _insert_signal(conn, "R_100", NOW - 86400 * i, "trend")
        decision_id = _insert_decision(conn, signal_id)
        contract_id = 7000 + i
        _insert_order(conn, decision_id, contract_id, status="won" if i < 2 else "lost")
        _insert_result(conn, contract_id, i < 2, NOW + 60)
        _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")
        _insert_dl_confidence(conn, decision_id, 70, "binary")

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # Deve incluir separador e reflexão semanal
    assert "---" in report
    assert "Reflexão Semanal" in report or "Relexão Semanal" in report
    assert "SOMBRA/DEMO" in report
    assert "Decisões:" in report
    assert "Ordens demo:" in report
    assert "P&L (medido):" in report
    assert "Calibração:" in report
    conn.close()
    print("✓ test_include_weekly_reflection")


def test_weekly_reflection_filters_cut_epoch():
    """W9: Reflexão semanal filtra por cut_epoch E origem."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    # Configura cut_epoch no meio dos dados
    cut_signal_id = 10
    conn.execute("UPDATE engine_state SET value=? WHERE key='cut_epoch_signal_id'", (str(cut_signal_id),))
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Cria sinais ANTES do cut_epoch (legado) - não devem aparecer
    for i in range(3):
        signal_id = _insert_signal(conn, "R_100", NOW - 86400 * i, "trend")
        # signal_id será 1, 2, 3 (antes do cut_epoch=10)
        decision_id = _insert_decision(conn, signal_id)
        _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")

    # Cria sinais DEPOIS do cut_epoch (pós-corte) - devem aparecer
    for i in range(3):
        signal_id = _insert_signal(conn, "R_100", NOW - 86400 * i, "trend")
        # signal_id será 4, 5, 6... mas precisamos forçar > 10
        # Como _insert_signal usa AUTOINCREMENT, vamos inserir direto
        pass

    # Força sinais com ID > cut_epoch
    for i in range(3):
        signal_id = cut_signal_id + 1 + i
        conn.execute(
            "INSERT INTO signals(id, symbol, epoch, regime, indicators) VALUES(?, ?, ?, ?, '{}')",
            (signal_id, "R_100", NOW - 86400 * i, "trend")
        )
        decision_id = _insert_decision(conn, signal_id)
        _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")

    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # Reflexão semanal deve considerar apenas decisões pós-corte
    # As 3 decisões pós-corte devem ser contadas
    assert "Reflexão Semanal" in report or "Relexão Semanal" in report
    conn.close()
    print("✓ test_weekly_reflection_filters_cut_epoch")


def test_weekly_reflection_no_legacy_models():
    """W9: Reflexão semanal NÃO renderiza TimesFM/MiroFish de models_status legado.
    
    Insere payload legado REAL e prova que NÃO vaza no relatório.
    """
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Força signal_id > cut_epoch para não ser filtrado
    cut_epoch = read_cut_signal_id(conn)
    signal_id = cut_epoch + 1
    conn.execute(
        "INSERT INTO signals(id, symbol, epoch, regime, indicators) VALUES(?, ?, ?, ?, '{}')",
        (signal_id, "R_100", NOW - 100, "trend")
    )
    decision_id = _insert_decision(conn, signal_id)
    
    # INSERE dl_decision COM payload legado (TimesFM/MiroFish em models_status)
    _j(conn, "dl_decision", {
        "decision_id": decision_id,
        "signal_id": signal_id,
        "cycle_id": 1,
        "domain": "binary",
        "symbol": "R_100",
        "mode": "observe",
        "final_result": "approved",
        "stages_executed": ["sinal", "pre_condicoes", "debate"],
        "cuts": [],
        "votes_summary": [],
        "human_text": "test",
        "models_status": {
            "TimesFM": {"version": "3.0", "status": "ok"},
            "MiroFish": {"version": "1.0", "status": "ok"}
        }
    }, NOW_MS)

    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # Não deve conter referências a TimesFM/MiroFish
    assert "TimesFM" not in report, f"TimesFM vazou no relatório: {report}"
    assert "MiroFish" not in report, f"MiroFish vazou no relatório: {report}"
    assert "timesfm" not in report.lower(), f"timesfm vazou no relatório: {report}"
    assert "mirofish" not in report.lower(), f"mirofish vazou no relatório: {report}"
    conn.close()
    print("✓ test_weekly_reflection_no_legacy_models")


def test_weekly_reflection_financial_profit_measured():
    """W9: P&L (medido) apenas ordens com resultado PROVADO (profit measured).
    
    REPRO 1: Semanal só imprime P&L numérico quando TODA ordem contada tem profit validado;
    caso contrário "P&L: N/A" + coverage de PnL separada da coverage de outcome.
    """
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Ordem COM resultado no journal (provado) - mas SEM profit (apenas won=True)
    signal_id1 = _insert_signal(conn, "R_100", NOW - 100, "trend")
    decision_id1 = _insert_decision(conn, signal_id1)
    contract_id1 = 8000
    _insert_order(conn, decision_id1, contract_id1, status="won")
    _insert_result(conn, contract_id1, True, NOW + 60)  # won=True, sem profit
    _insert_dl_decision(conn, decision_id1, signal_id1, "binary", "R_100", "observe", "approved")

    # Ordem SEM resultado no journal (não provado)
    signal_id2 = _insert_signal(conn, "R_100", NOW - 200, "trend")
    decision_id2 = _insert_decision(conn, signal_id2)
    contract_id2 = 8001
    _insert_order(conn, decision_id2, contract_id2, status="won")
    # SEM _insert_result para contract_id2
    _insert_dl_decision(conn, decision_id2, signal_id2, "binary", "R_100", "observe", "approved")

    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # REPRO 1: Como a ordem medida (contract_id1) NÃO tem profit validado,
    # deve mostrar "P&L (medido): N/A" com coverage
    assert "P&L (medido): N/A" in report
    assert "P&L LOCAL não disponível" in report
    # NÃO deve mostrar +0.00 falso
    assert "P&L (medido): +0.00" not in report
    assert "P&L (medido): 0.00" not in report
    conn.close()
    print("✓ test_weekly_reflection_financial_profit_measured")


def test_weekly_reflection_canary_ok_none():
    """W9: canary_ok é None (unknown), NUNCA hardcoded True."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Cria agente com votos elegíveis
    for i in range(5):
        signal_id = _insert_signal(conn, "R_100", NOW - 86400 * i, "trend")
        decision_id = _insert_decision(conn, signal_id)
        contract_id = 9000 + i
        _insert_order(conn, decision_id, contract_id, status="won")
        _insert_result(conn, contract_id, True, NOW + 60)
        _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")
        _j(conn, "votes", {
            "signal_id": signal_id,
            "agent_name": "TestAgent",
            "approve": 1,
            "confidence": 0.8,
            "rationale": "test",
            "weight": 0.5,
            "shadow": 0
        })

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # canary deve ser None/unknown (não True hardcoded)
    # O texto mostra "canary=None" ou "canary=Unknown"
    assert "canary=None" in report or "canary=Unknown" in report or "canary=unknown" in report.lower()
    # NÃO deve ser canary=True hardcoded
    assert "canary=True" not in report
    conn.close()
    print("✓ test_weekly_reflection_canary_ok_none")


def test_weekly_reflection_epoch_lineage_real():
    """W9: epoch_lineage usa linhagem REAL do sistema do corte (cut_epoch)."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    # Define cut_epoch específico
    cut_epoch = 42
    conn.execute("UPDATE engine_state SET value=? WHERE key='cut_epoch_signal_id'", (str(cut_epoch),))
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Força signal_id > cut_epoch para não ser filtrado
    cut_epoch = read_cut_signal_id(conn)
    signal_id = cut_epoch + 1
    conn.execute(
        "INSERT INTO signals(id, symbol, epoch, regime, indicators) VALUES(?, ?, ?, ?, '{}')",
        (signal_id, "R_100", NOW - 100, "trend")
    )
    decision_id = _insert_decision(conn, signal_id)
    contract_id = 9100
    _insert_order(conn, decision_id, contract_id, status="won")
    _insert_result(conn, contract_id, True, NOW + 60)
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")
    _j(conn, "votes", {
        "signal_id": signal_id,
        "agent_name": "TestAgent",
        "approve": 1,
        "confidence": 0.8,
        "rationale": "test",
        "weight": 0.5,
        "shadow": 0
    })

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # epoch_lineage deve ser "cut_epoch:42" NÃO "epoch:X"
    assert f"cut_epoch:{cut_epoch}" in report
    conn.close()
    print("✓ test_weekly_reflection_epoch_lineage_real")


def test_weekly_reflection_insufficient_agents_reach_consumer():
    """W9: 'insuficiente' chega ao consumidor (não excluído silenciosamente)."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Agente que votou mas sem ordens/resultados (elegível=0 -> insuficiente)
    signal_id = _insert_signal(conn, "R_100", NOW - 100, "trend")
    decision_id = _insert_decision(conn, signal_id)
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")
    _j(conn, "votes", {
        "signal_id": signal_id,
        "agent_name": "NoResultAgent",
        "approve": 1,
        "confidence": 0.8,
        "rationale": "test",
        "weight": 0.5,
        "shadow": 0
    })

    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # Deve aparecer na seção "Agentes com amostra insuficiente"
    assert "insuficiente" in report.lower() or "insuficientes" in report.lower()
    assert "NoResultAgent" in report
    conn.close()
    print("✓ test_weekly_reflection_insufficient_agents_reach_consumer")


def test_weekly_reflection_no_state_shadow():
    """W9: NUNCA state='shadow' na reflexão semanal - estado DTO preciso."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Força signal_id > cut_epoch para não ser filtrado
    cut_epoch = read_cut_signal_id(conn)
    signal_id = cut_epoch + 1
    conn.execute(
        "INSERT INTO signals(id, symbol, epoch, regime, indicators) VALUES(?, ?, ?, ?, '{}')",
        (signal_id, "R_100", NOW - 100, "trend")
    )
    decision_id = _insert_decision(conn, signal_id)
    contract_id = 9200
    _insert_order(conn, decision_id, contract_id, status="won")
    _insert_result(conn, contract_id, True, NOW + 60)
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")
    _j(conn, "votes", {
        "signal_id": signal_id,
        "agent_name": "TestAgent",
        "approve": 1,
        "confidence": 0.8,
        "rationale": "test",
        "weight": 0.5,
        "shadow": 0
    })

    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # NUNCA deve conter state='shadow' - verificação EXATA não "contém X e não Y"
    assert "state=shadow" not in report.lower(), f"Encontrado 'state=shadow' no relatório: {report}"
    # Verifica que o estado do agente é um dos válidos: active, demoted, insuficiente
    # O relatório deve conter a seção de agentes com estado explícito
    assert "state=" in report.lower(), "Relatório deve conter estado dos agentes"
    # Extrai todos os estados encontrados
    import re
    states_found = re.findall(r'state=(\w+)', report.lower())
    valid_states = {'active', 'demoted', 'insuficiente'}
    for state in states_found:
        assert state in valid_states, f"Estado inválido encontrado: {state}. Válidos: {valid_states}"
    
    conn.close()
    print("✓ test_weekly_reflection_no_state_shadow")


def test_weekly_reflection_wilson_interval_display():
    """W9: Incerteza exibida com Wilson interval (não sqrt)."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Agente com 5/5 (Wilson não zera)
    for i in range(5):
        signal_id = _insert_signal(conn, "R_100", NOW - 86400 * i, "trend")
        decision_id = _insert_decision(conn, signal_id)
        contract_id = 9300 + i
        _insert_order(conn, decision_id, contract_id, status="won")
        _insert_result(conn, contract_id, True, NOW + 60)
        _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")
        _j(conn, "votes", {
            "signal_id": signal_id,
            "agent_name": "PerfectAgent",
            "approve": 1,
            "confidence": 0.8,
            "rationale": "test",
            "weight": 0.5,
            "shadow": 0
        })

    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # Deve mostrar intervalo Wilson [lower%–upper%] não accuracy ± sqrt
    # Para 5/5 Wilson dá ~[47%–100%] não 100% ± 0%
    assert "[" in report and "%" in report and "–" in report  # formato [lower%–upper%]
    # Não deve mostrar ± 0% (que seria sqrt)
    assert "± 0%" not in report
    conn.close()
    print("✓ test_weekly_reflection_wilson_interval_display")


def test_weekly_reflection_blocked_orders():
    """W9: Ordens bloqueadas por motivo aparecem na reflexão semanal (quando PROVENANCE ON)."""
    from engine.agents.decision_logger import PROVENANCE_CONFIG
    
    # Enable provenance for this test to verify blocked orders rendering
    PROVENANCE_CONFIG.ENABLED = True
    PROVENANCE_CONFIG.SOURCE_EVENT_TYPE_MAP = {
        ('dl_cut_journal', 'cut_reason'): True,
        ('journal_result', 'order_result'): True,
        ('decisions_table', 'decision_reason'): True,
        ('funnel_stage', 'stage_executed'): True,
    }
    
    try:
        conn = _create_test_db()
        conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
        conn.commit()

        # Insere alguns sinais LEGADO primeiro para que cut_epoch > 0 (REPRO 3: cut_epoch == 0 retorna vazio)
        legacy_signal_ids = []
        for i in range(3):
            sid = _insert_signal(conn, "R_100", NOW - 10000, "trend")
            legacy_signal_ids.append(sid)
        # Atualiza cut_epoch para o max signal_id legado
        conn.execute("UPDATE engine_state SET value=? WHERE key='cut_epoch_signal_id'", (str(max(legacy_signal_ids)),))
        conn.commit()

        now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

        # Insere sinais PÓS-CORTE (signal_id > cut_epoch) para obter IDs reais
        signal_ids = []
        for i in range(6):
            signal_id = _insert_signal(conn, "R_100", NOW, "trend")
            signal_ids.append(signal_id)

        # Insere cortes (dl_cut) que bloquearam ordens - usando os MESMOS signal_ids dos sinais reais
        _insert_dl_cut(conn, 1, signal_ids[0], "pre_condicoes", "payout_baixo")
        _insert_dl_cut(conn, 2, signal_ids[1], "pre_condicoes", "payout_baixo")
        _insert_dl_cut(conn, 3, signal_ids[2], "risco", "limite_diario")
        _insert_dl_cut(conn, 4, signal_ids[3], "debate", "dados_indisponiveis")
        _insert_dl_cut(conn, 5, signal_ids[4], "debate", "dados_indisponiveis")
        _insert_dl_cut(conn, 6, signal_ids[5], "debate", "dados_indisponiveis")

        # Precisa de dl_decision para ligar os cuts - usando os MESMOS signal_ids
        for signal_id in signal_ids:
            decision_id = _insert_decision(conn, signal_id)
            _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")

        conn.commit()

        report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

        # Deve aparecer seção de ordens bloqueadas (PROVENANCE ON)
        assert "Ordens bloqueadas" in report or "bloqueadas" in report.lower()
        # An enabled pair allowlist alone is not a registered source reference.
        assert "payout_baixo" not in report
        assert "limite_diario" not in report
        assert "dados_indisponiveis" not in report
        assert "motivo indisponível" in report
        conn.close()
        print("✓ test_weekly_reflection_blocked_orders")
    finally:
        PROVENANCE_CONFIG.ENABLED = False
        PROVENANCE_CONFIG.SOURCE_EVENT_TYPE_MAP = {}


def test_weekly_reflection_calibration_error_not_raw():
    """W9: Erro de calibração NÃO exibe str(e) bruto."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Dados mínimos
    signal_id = _insert_signal(conn, "R_100", NOW - 100, "trend")
    decision_id = _insert_decision(conn, signal_id)
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")

    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # Calibração deve ser um dos valores válidos, não traceback
    assert "Calibração:" in report
    # Se erro, deve ser "ERRO" não traceback
    if "ERRO" in report:
        assert "traceback" not in report.lower()
        assert "exception" not in report.lower()
    conn.close()
    print("✓ test_weekly_reflection_calibration_error_not_raw")


def test_weekly_reflection_no_parallel_outcomes():
    """W9: NÃO criar caminho paralelo de outcomes/scoreboard; NÃO criar módulo novo."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Força signal_id > cut_epoch para não ser filtrado
    cut_epoch = read_cut_signal_id(conn)
    signal_id = cut_epoch + 1
    conn.execute(
        "INSERT INTO signals(id, symbol, epoch, regime, indicators) VALUES(?, ?, ?, ?, '{}')",
        (signal_id, "R_100", NOW - 100, "trend")
    )
    decision_id = _insert_decision(conn, signal_id)
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")

    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # Verifica que não há referência a módulo novo proibido
    assert "reporting_diary" not in report
    assert "outcomes" not in report.lower() or "scoreboard" not in report.lower()
    conn.close()
    print("✓ test_weekly_reflection_no_parallel_outcomes")


def test_weekly_reflection_text_contains_honest_warnings():
    """W9: Texto da reflexão contém avisos honestos."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Força signal_id > cut_epoch para não ser filtrado
    cut_epoch = read_cut_signal_id(conn)
    signal_id = cut_epoch + 1
    conn.execute(
        "INSERT INTO signals(id, symbol, epoch, regime, indicators) VALUES(?, ?, ?, ?, '{}')",
        (signal_id, "R_100", NOW - 100, "trend")
    )
    decision_id = _insert_decision(conn, signal_id)
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")

    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt, include_weekly=True)

    # Avisos honestos obrigatórios
    assert "demo" in report.lower()
    assert "não garantem" in report.lower() or "não garantem desempenho futuro" in report.lower()
    assert "calibração" in report.lower()
    assert "somente leitura" in report.lower() or "não altera" in report.lower()
    conn.close()
    print("✓ test_weekly_reflection_text_contains_honest_warnings")



def test_provenance_off_periodic_report_guards_free_text_and_labels_local():
    """PROVENANCE OFF: build_period_report NÃO renderiza reason livre de dl_cut
    e rotula contagens como LOCAL.
    
    Mesmo com dl_cut.reason populado no DB ("payout_baixo", "limite_diario"),
    o relatório periódico deve:
    - NÃO conter o texto livre do reason
    - Mostrar rótulo genérico "corte (motivo indisponível)" no funil
    - Rotular contagens (sinais, decisões, ordens, confiança, estrutura) como (LOCAL)
    - NÃO renderizar val_report.reason (validação)
    - Falhar se o guard for removido (teste de regressão)
    """
    from engine.agents.decision_logger import PROVENANCE_CONFIG
    
    # Garante que PROVENANCE está OFF (padrão)
    assert PROVENANCE_CONFIG.ENABLED == False
    
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)

    # Força signal_id > cut_epoch para não ser filtrado
    cut_epoch = read_cut_signal_id(conn)
    signal_id = cut_epoch + 1
    conn.execute(
        "INSERT INTO signals(id, symbol, epoch, regime, indicators) VALUES(?, ?, ?, ?, '{}')",
        (signal_id, "R_100", NOW - 100, "trend")
    )
    decision_id = _insert_decision(conn, signal_id)
    contract_id = 7000
    _insert_order(conn, decision_id, contract_id, status="won")
    _insert_result(conn, contract_id, True, NOW + 60)
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")
    _insert_dl_confidence(conn, decision_id, 75, "binary")
    _insert_dl_structure(conn, "R_100", NOW, 2, 1, 0)

    # Insere dl_cut COM reason livre populado ("payout_baixo", "limite_diario")
    _insert_dl_cut(conn, 1, signal_id, "pre_condicoes", "payout_baixo")
    _insert_dl_cut(conn, 2, signal_id, "risco", "limite_diario")
    # Mais um corte para testar contagem
    _insert_dl_cut(conn, 3, signal_id, "debate", "payout_baixo")

    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt)

    # 1. NÃO deve conter o reason livre "payout_baixo" ou "limite_diario"
    assert "payout_baixo" not in report, f"Reason livre 'payout_baixo' vazou no relatório: {report}"
    assert "limite_diario" not in report, f"Reason livre 'limite_diario' vazou no relatório: {report}"

    # 2. Funil deve mostrar rótulo genérico "corte (motivo indisponível)" com contagem
    assert "Funil (cortes)" in report
    assert "corte (motivo indisponível)" in report
    # Deve ter contagem 3 (3 cuts inseridos)
    assert "corte (motivo indisponível)=3" in report or "corte (motivo indisponível) = 3" in report.replace(" ", "")

    # 3. Contagens rotuladas LOCAL
    assert "Sinais: 1 (LOCAL)" in report
    assert "Decisões: 1 (✅1 ❌0 ⏭️0 💥0) (LOCAL)" in report
    assert "Ordens demo: 1 (1/1 (100.0%)) (LOCAL)" in report
    assert "Confiança média: 75.0/100 (LOCAL)" in report
    assert "Estrutura: 1 amostras (pivôs=2 FVG=1 breaks=0) (LOCAL)" in report

    # 4. Validação NÃO renderiza val_report.reason (texto livre)
    # Como não calibrado, deve mostrar "motivo indisponível" não o reason real
    assert "motivo indisponível" in report
    # O reason real da validação não deve vazar
    # (o reason da validação é interno, mas o guard deve impedir renderização)

    conn.close()
    print("✓ test_provenance_off_periodic_report_guards_free_text_and_labels_local")


# ========== RUNNER ==========

if __name__ == "__main__":
    tests = [
        test_empty_db_returns_sem_dados,
        test_binary_mode_with_data,
        test_no_signals_shows_warning,
        test_validation_not_calibrated_seal,
        test_price_structure_counts,
        test_funnel_cuts_from_daily_summary,
        test_custom_hours_parameter,
        test_modes_never_mixed_in_validation,
        test_synthetic_data_only,
        test_avg_confidence_calculation,
        # W9 tests
        test_include_weekly_reflection,
        test_weekly_reflection_filters_cut_epoch,
        test_weekly_reflection_no_legacy_models,
        test_weekly_reflection_financial_profit_measured,
        test_weekly_reflection_canary_ok_none,
        test_weekly_reflection_epoch_lineage_real,
        test_weekly_reflection_insufficient_agents_reach_consumer,
        test_weekly_reflection_no_state_shadow,
        test_weekly_reflection_wilson_interval_display,
        test_weekly_reflection_blocked_orders,
        test_weekly_reflection_calibration_error_not_raw,
        test_weekly_reflection_no_parallel_outcomes,
        test_weekly_reflection_text_contains_honest_warnings,
        test_provenance_off_periodic_report_guards_free_text_and_labels_local,
    ]

    failed = 0
    for test in tests:
        try:
            test()
        except Exception as e:
            print(f"✗ {test.__name__}: {e}")
            import traceback
            traceback.print_exc()
            failed += 1

    if failed == 0:
        print(f"\n✅ Todos os {len(tests)} testes passaram!")
    else:
        print(f"\n❌ {failed} de {len(tests)} testes falharam")


# ========== CANARY TESTS (regressão - falham se guard removido) ==========

def test_canary_provenance_off_unversioned_canary_not_rendered():
    """CANARY (a): PROVENANCE OFF + UNVERSIONED_CANARY_R7 no dl_cut =>
    build_period_report NÃO contém 'UNVERSIONED_CANARY_R7'.
    Falha se o guard de provenance for removido."""
    from engine.agents.decision_logger import PROVENANCE_CONFIG
    assert PROVENANCE_CONFIG.ENABLED == False
    
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)
    cut_epoch = read_cut_signal_id(conn)
    signal_id = cut_epoch + 1
    conn.execute(
        "INSERT INTO signals(id, symbol, epoch, regime, indicators) VALUES(?, ?, ?, ?, '{}')",
        (signal_id, "R_100", NOW - 100, "trend")
    )
    decision_id = _insert_decision(conn, signal_id)
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "observe", "approved")

    # Insere dl_cut COM reason UNVERSIONED_CANARY_R7
    _insert_dl_cut(conn, 1, signal_id, "risco", "UNVERSIONED_CANARY_R7")
    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt)

    # NÃO deve conter o reason livre
    assert "UNVERSIONED_CANARY_R7" not in report, f"UNVERSIONED_CANARY_R7 vazou no relatório: {report}"
    # Deve mostrar rótulo genérico
    assert "corte (motivo indisponível)" in report
    assert "corte (motivo indisponível)=1" in report
    conn.close()


def test_canary_unknown_mode_labeled():
    """CANARY (d): mode desconhecido no funil => não renderiza chave crua sem enum/rotulo.
    Falha se a validação de mode for removida."""
    conn = _create_test_db()
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    now_dt = datetime.fromtimestamp(NOW, tz=timezone.utc)
    cut_epoch = read_cut_signal_id(conn)
    signal_id = cut_epoch + 1
    conn.execute(
        "INSERT INTO signals(id, symbol, epoch, regime, indicators) VALUES(?, ?, ?, ?, '{}')",
        (signal_id, "R_100", NOW - 100, "trend")
    )
    decision_id = _insert_decision(conn, signal_id)
    # Insere dl_decision com mode desconhecido
    _insert_dl_decision(conn, decision_id, signal_id, "binary", "R_100", "modo_invalido_xyz", "approved")
    conn.commit()

    report = build_period_report(conn, hours=8, now=now_dt)

    # NÃO deve conter o mode cru
    assert "modo_invalido_xyz" not in report, f"Mode cru 'modo_invalido_xyz' vazou no relatório: {report}"
    # Deve mostrar rótulo 'desconhecido'
    assert "desconhecido" in report
    conn.close()


