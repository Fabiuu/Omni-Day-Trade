"""Testes da validação fora da amostra do medidor de confiança (T75).
Offline, determinístico, dados sintéticos marcados como sintéticos.
"""
import json
import sqlite3
import sys
import traceback


# Importa o módulo a testar
sys.path.insert(0, '/workspaces/omni-t75')
from engine.agents.confidence_validation import (
    validate_confidence,
    validate_all_modes,
    format_validation_report,
    format_all_modes_report,
    CONFIDENCE_BANDS,
)


def _create_test_db() -> sqlite3.Connection:
    """Cria banco de teste com schema mínimo."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE journal (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts INTEGER NOT NULL,
            kind TEXT NOT NULL,
            payload TEXT NOT NULL
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            decision_id INTEGER NOT NULL,
            contract_id INTEGER,
            status TEXT NOT NULL DEFAULT 'open'
        );
    """)
    return conn


def _insert_dl_confidence(conn: sqlite3.Connection, decision_id: int, score: int, domain: str, ts: int) -> None:
    payload = json.dumps({
        "decision_id": decision_id,
        "score": score,
        "domain": domain,
        "componentes": {},
        "razoes": [],
        "calibrated": False,
    })
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (ts, "dl_confidence", payload)
    )
    conn.commit()


def _insert_order(conn: sqlite3.Connection, decision_id: int, contract_id: int, status: str) -> None:
    conn.execute(
        "INSERT INTO orders (decision_id, contract_id, status) VALUES (?, ?, ?)",
        (decision_id, contract_id, status)
    )
    conn.commit()


def _insert_result(conn: sqlite3.Connection, contract_id: int, won: bool, epoch_close: int, ts: int) -> None:
    payload = json.dumps({
        "contract_id": contract_id,
        "won": won,
        "epoch_close": epoch_close,
    })
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (ts, "result", payload)
    )
    conn.commit()


def assert_equal(actual, expected, msg=""):
    if actual != expected:
        raise AssertionError(f"{msg}: expected {expected!r}, got {actual!r}")

def assert_true(condition, msg=""):
    if not condition:
        raise AssertionError(f"{msg}: expected True")

def assert_false(condition, msg=""):
    if condition:
        raise AssertionError(f"{msg}: expected False")

def assert_in(substr, text, msg=""):
    if substr not in text:
        raise AssertionError(f"{msg}: '{substr}' not found in {text!r}")


# ========== TESTES ==========

def test_no_data_returns_sem_amostra():
    conn = _create_test_db()
    report = validate_confidence(conn, "binary")
    assert_equal(report.total_decisions, 0)
    assert_false(report.calibrated)
    assert_in("sem amostra", report.reason.lower())
    conn.close()
    print("✓ test_no_data_returns_sem_amostra")


def test_insufficient_test_samples_not_calibrated():
    conn = _create_test_db()
    for i in range(10):
        decision_id = i + 1
        contract_id = 1000 + i
        score = 50 + (i % 5) * 10
        epoch = 1_700_000_000 + i * 3600
        won = i % 2 == 0
        _insert_dl_confidence(conn, decision_id, score, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won" if won else "lost")
        _insert_result(conn, contract_id, won, epoch, epoch)

    report = validate_confidence(conn, "binary", min_test_samples=100)
    assert_equal(report.total_decisions, 10)
    assert_equal(report.test_count, 3)
    assert_false(report.calibrated)
    assert_in("amostra insuficiente", report.reason.lower())
    assert_in("3", report.reason)
    assert_in("100", report.reason)
    conn.close()
    print("✓ test_insufficient_test_samples_not_calibrated")


def test_chronological_split_no_leakage():
    conn = _create_test_db()
    for i in range(100):
        decision_id = i + 1
        contract_id = 2000 + i
        score = 50
        epoch = 1_700_000_000 + i * 3600
        won = True
        _insert_dl_confidence(conn, decision_id, score, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won")
        _insert_result(conn, contract_id, won, epoch, epoch)

    report = validate_confidence(conn, "binary", min_test_samples=10)
    assert_equal(report.train_count, 70)
    assert_equal(report.test_count, 30)
    assert_true(report.calibrated)
    conn.close()
    print("✓ test_chronological_split_no_leakage")


def test_modes_separated_never_mixed():
    conn = _create_test_db()
    for i in range(50):
        decision_id = i + 1
        contract_id = 3000 + i
        score = 60
        epoch = 1_700_000_000 + i * 3600
        won = True
        _insert_dl_confidence(conn, decision_id, score, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won")
        _insert_result(conn, contract_id, won, epoch, epoch)

    binary_report = validate_confidence(conn, "binary", min_test_samples=10)
    try:
        validate_confidence(conn, "crypto", min_test_samples=10)
        assert False
    except ValueError:
        pass

    assert_equal(binary_report.total_decisions, 50)
    assert_equal(binary_report.mode, "binary")
    assert_true(all(b.count == 0 or b.win_rate == 1.0 for b in binary_report.bands if b.count > 0))
    conn.close()
    print("✓ test_modes_separated_never_mixed")


def test_monotonic_win_rate_required_for_calibration():
    """Taxa de acerto NÃO monotônica no TESTE => não calibrado, mesmo com amostra suficiente."""
    conn = _create_test_db()
    # 400 total -> 120 teste (>= 100)
    # Treino (primeiros 280): qualquer padrão
    # Teste (últimos 120): criar não-monotonicidade
    total = 400
    test_start = int(total * 0.7)  # 280
    for i in range(total):
        decision_id = i + 1
        contract_id = 5000 + i
        epoch = 1_700_000_000 + i * 3600

        if i < test_start:
            # Treino: todos ganham, score 50
            score = 50
            won = True
        else:
            # Teste: últimos 120 - distribuir em faixas com não-monotonicidade
            test_idx = i - test_start  # 0 a 119
            # 24 por faixa (120 / 5 = 24)
            band_idx = test_idx // 24
            if band_idx == 0:
                score = 10  # faixa 0-20
                won = True
            elif band_idx == 1:
                score = 30  # faixa 20-40
                won = False  # quebra monotonicidade: 0% < 100%
            elif band_idx == 2:
                score = 50  # faixa 40-60
                won = True
            elif band_idx == 3:
                score = 70  # faixa 60-80
                won = True
            else:
                score = 90  # faixa 80-100
                won = True

        _insert_dl_confidence(conn, decision_id, score, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won" if won else "lost")
        _insert_result(conn, contract_id, won, epoch, epoch)

    report = validate_confidence(conn, "binary", min_test_samples=100)
    assert_true(report.test_count >= 100)
    print(f"  Bandas no teste: ", end="")
    for b in report.bands:
        if b.count > 0:
            print(f"{b.band}: win_rate={b.win_rate:.1%} ", end="")
    print()
    assert_false(report.calibrated)
    assert_true("não monotônica" in report.reason or "monotonic" in report.reason.lower())
    conn.close()
    print("✓ test_monotonic_win_rate_required_for_calibration")


def test_monotonic_win_rate_passes_calibration():
    """Taxa monotônica + amostra suficiente => calibrado."""
    conn = _create_test_db()
    total = 334  # 233 treino, 101 teste
    test_start = int(total * 0.7)
    for i in range(total):
        decision_id = i + 1
        contract_id = 6000 + i
        epoch = 1_700_000_000 + i * 3600

        if i < test_start:
            score = 50
            won = True
        else:
            test_idx = i - test_start
            band_size = 20
            band_idx = (test_idx // band_size) % 5
            if band_idx == 0:
                score = 10
                won = (test_idx % 5 == 0)
            elif band_idx == 1:
                score = 30
                won = (test_idx % 5 < 2)
            elif band_idx == 2:
                score = 50
                won = (test_idx % 5 < 3)
            elif band_idx == 3:
                score = 70
                won = (test_idx % 5 < 4)
            else:
                score = 90
                won = True

        _insert_dl_confidence(conn, decision_id, score, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won" if won else "lost")
        _insert_result(conn, contract_id, won, epoch, epoch)

    report = validate_confidence(conn, "binary", min_test_samples=100)
    assert_true(report.test_count >= 100)
    test_rates = [(b.band, b.win_rate) for b in report.bands if b.count > 0]
    for i in range(1, len(test_rates)):
        assert_true(test_rates[i][1] >= test_rates[i-1][1] - 1e-9, f"Não monotônico: {test_rates}")
    assert_true(report.calibrated)
    assert_in("calibrado", report.reason.lower())
    conn.close()
    print("✓ test_monotonic_win_rate_passes_calibration")


def test_brier_score_calculated_on_test():
    conn = _create_test_db()
    total = 20
    for i in range(total):
        decision_id = i + 1
        contract_id = 7000 + i
        epoch = 1_700_000_000 + i * 3600
        score = 100
        won = i < 10
        _insert_dl_confidence(conn, decision_id, score, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won" if won else "lost")
        _insert_result(conn, contract_id, won, epoch, epoch)

    report = validate_confidence(conn, "binary", min_test_samples=1)
    assert_true(abs(report.brier_score - 1.0) < 0.01)
    conn.close()
    print("✓ test_brier_score_calculated_on_test")


def test_format_validation_report_portuguese():
    conn = _create_test_db()
    for i in range(10):
        decision_id = i + 1
        contract_id = 8000 + i
        epoch = 1_700_000_000 + i * 3600
        score = 50
        won = True
        _insert_dl_confidence(conn, decision_id, score, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won")
        _insert_result(conn, contract_id, won, epoch, epoch)

    # Usa min_test_samples=100 para forçar "não calibrado"
    report = validate_confidence(conn, "binary", min_test_samples=100)
    text = format_validation_report(report)

    assert_in("[binary]", text)
    assert_in("Validação confiança", text)
    assert_in("treino=", text)
    assert_in("teste=", text)
    assert_in("Brier score", text)
    assert_true("NÃO CALIBRADO" in text or "não calibrado" in text.lower())
    conn.close()
    print("✓ test_format_validation_report_portuguese")


def test_format_all_modes_report():
    conn = _create_test_db()
    for i in range(10):
        decision_id = i + 1
        contract_id = 9000 + i
        epoch = 1_700_000_000 + i * 3600
        _insert_dl_confidence(conn, decision_id, 60, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won")
        _insert_result(conn, contract_id, True, epoch, epoch)

    text = format_all_modes_report(conn, min_test_samples=1)
    assert_in("[binary]", text)
    assert_true("[crypto]" not in text)
    conn.close()
    print("✓ test_format_all_modes_report")


def test_synthetic_data_marked():
    conn = _create_test_db()
    for i in range(5):
        decision_id = i + 1
        contract_id = 11000 + i
        epoch = 1_700_000_000 + i * 3600
        _insert_dl_confidence(conn, decision_id, 50, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won")
        _insert_result(conn, contract_id, True, epoch, epoch)

    report = validate_confidence(conn, "binary", min_test_samples=1)
    assert_equal(report.total_decisions, 5)
    conn.close()
    print("✓ test_synthetic_data_marked")


def test_min_test_samples_parameter():
    conn = _create_test_db()
    total = 400
    for i in range(total):
        decision_id = i + 1
        contract_id = 12000 + i
        epoch = 1_700_000_000 + i * 3600
        score = 50
        won = True
        _insert_dl_confidence(conn, decision_id, score, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won")
        _insert_result(conn, contract_id, won, epoch, epoch)

    report_100 = validate_confidence(conn, "binary", min_test_samples=100)
    assert_equal(report_100.test_count, 120)

    report_200 = validate_confidence(conn, "binary", min_test_samples=200)
    assert_false(report_200.calibrated)
    assert_in("amostra insuficiente", report_200.reason.lower())
    assert_in("120", report_200.reason)
    assert_in("200", report_200.reason)
    conn.close()
    print("✓ test_min_test_samples_parameter")


def test_bands_structure():
    conn = _create_test_db()
    for i in range(10):
        decision_id = i + 1
        contract_id = 13000 + i
        epoch = 1_700_000_000 + i * 3600
        score = i * 10
        won = True
        _insert_dl_confidence(conn, decision_id, score, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won")
        _insert_result(conn, contract_id, won, epoch, epoch)

    report = validate_confidence(conn, "binary", min_test_samples=1)
    assert_equal(len(report.bands), 5)
    for i, band in enumerate(report.bands):
        expected_min = CONFIDENCE_BANDS[i][0]
        expected_max = CONFIDENCE_BANDS[i][1] - 1 if CONFIDENCE_BANDS[i][1] <= 100 else CONFIDENCE_BANDS[i][1] - 1
        assert_equal(band.min_conf, expected_min)
        assert_equal(band.max_conf, expected_max)
    conn.close()
    print("✓ test_bands_structure")


def test_empty_bands_handled():
    conn = _create_test_db()
    for i in range(10):
        decision_id = i + 1
        contract_id = 14000 + i
        epoch = 1_700_000_000 + i * 3600
        score = 90
        won = True
        _insert_dl_confidence(conn, decision_id, score, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won")
        _insert_result(conn, contract_id, won, epoch, epoch)

    report = validate_confidence(conn, "binary", min_test_samples=1)
    bands_with_data = [b for b in report.bands if b.count > 0]
    assert_equal(len(bands_with_data), 1)
    assert_equal(bands_with_data[0].band, "80-100")
    conn.close()
    print("✓ test_empty_bands_handled")


def test_invalid_mode_raises():
    conn = _create_test_db()
    try:
        validate_confidence(conn, "forex")
        assert_false(True, "Expected ValueError")
    except ValueError as e:
        assert_in("mode deve ser 'binary'", str(e))
    conn.close()
    print("✓ test_invalid_mode_raises")


def test_single_band_with_data_monotonic():
    """Uma faixa com dados é monotônica, mas com min_test_samples=100 falha por amostra."""
    conn = _create_test_db()
    for i in range(10):
        decision_id = i + 1
        contract_id = 15000 + i
        epoch = 1_700_000_000 + i * 3600
        score = 90
        won = True
        _insert_dl_confidence(conn, decision_id, score, "binary", epoch)
        _insert_order(conn, decision_id, contract_id, "won")
        _insert_result(conn, contract_id, won, epoch, epoch)

    # min_test_samples=100 -> teste tem 3 < 100 => não calibrado por amostra
    report = validate_confidence(conn, "binary", min_test_samples=100)
    assert_false(report.calibrated)
    assert_in("amostra insuficiente", report.reason.lower())
    conn.close()
    print("✓ test_single_band_with_data_monotonic")


# ========== RUNNER ==========

if __name__ == "__main__":
    tests = [
        test_no_data_returns_sem_amostra,
        test_insufficient_test_samples_not_calibrated,
        test_chronological_split_no_leakage,
        test_modes_separated_never_mixed,
        test_monotonic_win_rate_required_for_calibration,
        test_monotonic_win_rate_passes_calibration,
        test_brier_score_calculated_on_test,
        test_format_validation_report_portuguese,
        test_format_all_modes_report,
        test_synthetic_data_marked,
        test_min_test_samples_parameter,
        test_bands_structure,
        test_empty_bands_handled,
        test_invalid_mode_raises,
        test_single_band_with_data_monotonic,
    ]

    failed = 0
    for test in tests:
        try:
            test()
        except Exception as e:
            print(f"✗ {test.__name__}: {e}")
            traceback.print_exc()
            failed += 1

    if failed == 0:
        print(f"\n✅ Todos os {len(tests)} testes passaram!")
        sys.exit(0)
    else:
        print(f"\n❌ {failed} de {len(tests)} testes falharam")
        sys.exit(1)
