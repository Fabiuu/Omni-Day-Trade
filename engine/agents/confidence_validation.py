"""Validação fora da amostra do medidor de confiança.

Junta dl_confidence (score 0-100 por decisão) aos resultados reais (win/loss)
e calcula, POR modo (so binary), com divisão
cronológica (primeiros 70% treino, últimos 30% teste):
- taxa de acerto por faixa de confiança (0-20, 20-40, 40-60, 60-80, 80-100)
- erro de calibração (Brier) no teste
- calibrated=True SOMENTE se houver amostra mínima real (min 100 no teste, parâmetro)
  E a taxa de acerto crescer monotonicamente entre faixas com amostra;
  senão calibrated=False e motivo em português.
- Nunca inventa dados: sem resultados => relatório "sem amostra"
- Pesos de agentes só derivados de acerto medido (reuse scoreboard, não crie pesos manuais)
- Função que produz texto curto em português para o relatório das 8h.
"""

from __future__ import annotations

import json
import sqlite3
from engine.ops.cut_epoch import read_cut_signal_id
from dataclasses import dataclass
from typing import Optional


# Faixas de confiança (inclusive no início, exclusivo no fim, exceto última)
CONFIDENCE_BANDS = [(0, 20), (20, 40), (40, 60), (60, 80), (80, 101)]  # última inclui 100


@dataclass(frozen=True)
class BandStats:
    """Estatísticas de uma faixa de confiança."""
    band: str              # ex.: "0-20", "20-40", ...
    min_conf: int
    max_conf: int
    count: int             # número de decisões na faixa
    wins: int              # vitórias
    losses: int            # derrotas
    win_rate: float        # wins / count (0 se count == 0)
    brier_contrib: float   # contribuição para Brier score


@dataclass(frozen=True)
class ValidationReport:
    """Relatório de validação por modo."""
    mode: str              # "binary"
    total_decisions: int   # total de decisões com dl_confidence
    with_outcome: int      # decisões com resultado (win/loss) conhecido
    train_count: int       # decisões no treino (70%)
    test_count: int        # decisões no teste (30%)
    bands: tuple[BandStats, ...]  # estatísticas por faixa (no TESTE)
    brier_score: float     # Brier score no teste
    calibrated: bool       # True se amostra mínima + monotonia
    reason: str            # motivo se não calibrado (em português)
    # Metadados
    min_test_samples: int  # parâmetro de amostra mínima no teste


def _fetch_confidence_and_outcomes(conn: sqlite3.Connection, mode: str) -> list[dict]:
    """Busca decisões com dl_confidence e seus resultados (win/loss) para um modo.

    Retorna lista de dicts: {decision_id, score, domain, epoch_close, won}
    Ordenado por epoch_close (cronológico).
    """
    # Busca entradas dl_confidence no journal
    rows = conn.execute(
        """SELECT id, payload FROM journal WHERE kind = 'dl_confidence' ORDER BY id"""
    ).fetchall()

    # Busca resultados no journal (kind='result')
    result_rows = conn.execute(
        """SELECT id, payload FROM journal WHERE kind = 'result' ORDER BY id"""
    ).fetchall()

    # Mapeia contract_id -> (won, epoch_close) usando o último resultado válido
    latest_results = {}
    for row in result_rows:
        try:
            payload = json.loads(row["payload"])
            contract_id = payload.get("contract_id")
            won = payload.get("won")
            epoch_close = payload.get("epoch_close")
            if contract_id is None or won is None or epoch_close is None:
                continue
            latest_results[int(contract_id)] = (bool(won), int(epoch_close))
        except (TypeError, ValueError, json.JSONDecodeError, AttributeError):
            continue

    # Busca orders para ligar decision_id -> contract_id
    order_rows = conn.execute(
        """SELECT decision_id, contract_id, status FROM orders WHERE contract_id IS NOT NULL"""
    ).fetchall()
    decision_to_contract = {}
    for row in order_rows:
        if row["status"] in ("won", "lost"):
            decision_to_contract[row["decision_id"]] = row["contract_id"]

    # Epoch de corte: so decisoes de sinais pos-corte (fail-closed se ilegivel)
    cut = read_cut_signal_id(conn)
    valid_decisions = None
    if cut > 0:
        try:
            valid_decisions = {r[0] for r in conn.execute(
                "SELECT id FROM decisions WHERE signal_id > ?", (cut,)).fetchall()}
        except sqlite3.Error:
            valid_decisions = set()

    # Junta tudo
    results = []
    for row in rows:
        try:
            payload = json.loads(row["payload"])
            if payload.get("domain") != mode:
                continue
            decision_id = payload.get("decision_id")
            if valid_decisions is not None and decision_id not in valid_decisions:
                continue
            score = payload.get("score")
            if decision_id is None or score is None:
                continue
            contract_id = decision_to_contract.get(decision_id)
            if contract_id is None:
                continue
            result = latest_results.get(contract_id)
            if result is None:
                continue
            won, epoch_close = result
            results.append({
                "decision_id": decision_id,
                "score": int(score),
                "domain": mode,
                "epoch_close": epoch_close,
                "won": won,
            })
        except (TypeError, ValueError, json.JSONDecodeError, AttributeError):
            continue

    # Ordena cronologicamente por epoch_close
    results.sort(key=lambda x: x["epoch_close"])
    return results


def _compute_band_stats(decisions: list[dict]) -> tuple[BandStats, ...]:
    """Calcula estatísticas por faixa de confiança para uma lista de decisões."""
    band_data = {band: {"count": 0, "wins": 0, "losses": 0, "brier_sum": 0.0} for band in CONFIDENCE_BANDS}

    for d in decisions:
        score = d["score"]
        won = d["won"]
        # Encontra a faixa
        for band in CONFIDENCE_BANDS:
            if band[0] <= score < band[1]:
                band_data[band]["count"] += 1
                if won:
                    band_data[band]["wins"] += 1
                else:
                    band_data[band]["losses"] += 1
                # Brier: (prob - outcome)^2, onde prob = score/100, outcome = 1 se won else 0
                prob = score / 100.0
                outcome = 1.0 if won else 0.0
                band_data[band]["brier_sum"] += (prob - outcome) ** 2
                break

    bands = []
    for band in CONFIDENCE_BANDS:
        data = band_data[band]
        count = data["count"]
        wins = data["wins"]
        losses = data["losses"]
        win_rate = wins / count if count > 0 else 0.0
        brier_contrib = data["brier_sum"] / count if count > 0 else 0.0
        bands.append(BandStats(
            band=f"{band[0]}-{band[1]-1 if band[1] <= 100 else band[1]-1}",
            min_conf=band[0],
            max_conf=band[1]-1 if band[1] <= 100 else band[1]-1,
            count=count,
            wins=wins,
            losses=losses,
            win_rate=win_rate,
            brier_contrib=brier_contrib,
        ))
    return tuple(bands)


def _check_monotonic_win_rate(bands: tuple[BandStats, ...]) -> tuple[bool, str]:
    """Verifica se a taxa de acerto cresce monotonicamente entre faixas com amostra.

    Retorna (is_monotonic, reason). reason em português se não monotônico.
    """
    # Filtra apenas faixas com amostra (count > 0)
    bands_with_data = [b for b in bands if b.count > 0]
    if len(bands_with_data) < 2:
        return True, ""  # Com 0 ou 1 faixa com dados, considera monotônico

    prev_rate = bands_with_data[0].win_rate
    for i, band in enumerate(bands_with_data[1:], 1):
        if band.win_rate < prev_rate - 1e-9:  # tolerância numérica
            return False, (
                f"taxa de acerto não monotônica: faixa {bands_with_data[i-1].band} "
                f"({prev_rate:.1%}) > faixa {band.band} ({band.win_rate:.1%})"
            )
        prev_rate = band.win_rate
    return True, ""


def _calculate_brier_score(decisions: list[dict]) -> float:
    """Calcula Brier score médio para uma lista de decisões."""
    if not decisions:
        return 0.0
    total = 0.0
    for d in decisions:
        prob = d["score"] / 100.0
        outcome = 1.0 if d["won"] else 0.0
        total += (prob - outcome) ** 2
    return total / len(decisions)


def validate_confidence(
    conn: sqlite3.Connection,
    mode: str,
    *,
    min_test_samples: int = 100,
) -> ValidationReport:
    """Valida o medidor de confiança para um modo (binary).

    Args:
        conn: Conexão SQLite.
        mode: "binary".
        min_test_samples: Mínimo de resultados no teste para considerar calibrado (default 100).

    Returns:
        ValidationReport com estatísticas e veredito de calibração.
    """
    if mode != "binary":
        raise ValueError(f"mode deve ser 'binary', recebeu {mode!r}")

    all_decisions = _fetch_confidence_and_outcomes(conn, mode)
    total_decisions = len(all_decisions)

    if total_decisions == 0:
        return ValidationReport(
            mode=mode,
            total_decisions=0,
            with_outcome=0,
            train_count=0,
            test_count=0,
            bands=tuple(BandStats(
                band=f"{b[0]}-{b[1]-1 if b[1] <= 100 else b[1]-1}",
                min_conf=b[0],
                max_conf=b[1]-1 if b[1] <= 100 else b[1]-1,
                count=0, wins=0, losses=0, win_rate=0.0, brier_contrib=0.0
            ) for b in CONFIDENCE_BANDS),
            brier_score=0.0,
            calibrated=False,
            reason="sem amostra: nenhuma decisão com dl_confidence e resultado conhecido",
            min_test_samples=min_test_samples,
        )

    # Divisão cronológica: 70% treino, 30% teste
    split_idx = int(total_decisions * 0.7)
    train_decisions = all_decisions[:split_idx]
    test_decisions = all_decisions[split_idx:]

    train_count = len(train_decisions)
    test_count = len(test_decisions)

    if test_count == 0:
        return ValidationReport(
            mode=mode,
            total_decisions=total_decisions,
            with_outcome=total_decisions,
            train_count=train_count,
            test_count=0,
            bands=tuple(BandStats(
                band=f"{b[0]}-{b[1]-1 if b[1] <= 100 else b[1]-1}",
                min_conf=b[0],
                max_conf=b[1]-1 if b[1] <= 100 else b[1]-1,
                count=0, wins=0, losses=0, win_rate=0.0, brier_contrib=0.0
            ) for b in CONFIDENCE_BANDS),
            brier_score=0.0,
            calibrated=False,
            reason="sem amostra: teste vazio após divisão cronológica",
            min_test_samples=min_test_samples,
        )

    # Estatísticas por faixa no TESTE
    test_bands = _compute_band_stats(test_decisions)
    brier_score = _calculate_brier_score(test_decisions)

    # Verifica calibração
    calibrated = False
    reason = ""

    if test_count < min_test_samples:
        calibrated = False
        reason = f"amostra insuficiente no teste: {test_count} < {min_test_samples} (mínimo)"
    else:
        is_monotonic, mono_reason = _check_monotonic_win_rate(test_bands)
        if not is_monotonic:
            calibrated = False
            reason = mono_reason
        else:
            calibrated = True
            reason = "calibrado: amostra suficiente e taxa de acerto monotônica por faixa"

    return ValidationReport(
        mode=mode,
        total_decisions=total_decisions,
        with_outcome=total_decisions,
        train_count=train_count,
        test_count=test_count,
        bands=test_bands,
        brier_score=brier_score,
        calibrated=calibrated,
        reason=reason,
        min_test_samples=min_test_samples,
    )


def validate_all_modes(
    conn: sqlite3.Connection,
    *,
    min_test_samples: int = 100,
) -> dict[str, ValidationReport]:
    """Valida o modo binary.

    Returns:
        Dict com a chave "binary" -> ValidationReport.
    """
    return {
        "binary": validate_confidence(conn, "binary", min_test_samples=min_test_samples),
    }


def format_validation_report(report: ValidationReport) -> str:
    """Produz texto curto em português para o relatório das 8h."""
    if report.total_decisions == 0:
        return f"[{report.mode}] Confiança: sem amostra (nenhuma decisão com score e resultado)"

    lines = []
    lines.append(f"[{report.mode}] Validação confiança: {report.total_decisions} decisões, "
                 f"treino={report.train_count}, teste={report.test_count}")

    # Resumo das faixas no teste
    band_lines = []
    for band in report.bands:
        if band.count > 0:
            band_lines.append(f"  {band.band}: n={band.count}, acerto={band.win_rate:.1%}, Brier={band.brier_contrib:.4f}")
    if band_lines:
        lines.append("Faixas no teste:")
        lines.extend(band_lines)
    else:
        lines.append("Faixas no teste: sem dados")

    lines.append(f"Brier score (teste): {report.brier_score:.4f}")

    if report.calibrated:
        lines.append("✅ CALIBRADO: " + report.reason)
    else:
        lines.append("❌ NÃO CALIBRADO: " + report.reason)

    return "\n".join(lines)


def format_all_modes_report(conn: sqlite3.Connection, *, min_test_samples: int = 100) -> str:
    """Produz texto completo do relatório das 8h para ambos os modos."""
    reports = validate_all_modes(conn, min_test_samples=min_test_samples)
    parts = [format_validation_report(reports["binary"])]
    return "\n\n".join(parts)
