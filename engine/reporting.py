"""Relatório periódico (ex.: 8h) — síntese curta em português para WhatsApp.

Gera relatório agregado por período (padrão 8 horas), apenas leitura,
offline, sem rede, sem ordens reais. Marca SOMBRA/DEMO.

REPRO 3: As consultas são leituras locais não-atômicas (cada _fetch_* é
uma query separada). Contagens saem rotuladas (LOCAL) quando PROVENANCE
OFF, refletindo que total/ordens/W-L podem vir de instantes diferentes.

W9: Inclui reflexão semanal consolidada (consolidate_period) no relatório
quando solicitado, consumindo OUTPUT versionado do W2 (confidence_validation.py).
"""

from __future__ import annotations

import json
import math
import sqlite3
from engine.ops.cut_epoch import read_cut_signal_id
from datetime import datetime, timezone
from typing import Optional

from engine.agents.confidence_validation import validate_all_modes
from engine.agents.decision_logger import DecisionLogger, FUNNEL_STAGES, PROVENANCE_CONFIG, ProvenanceType, text_with_read_warning


def _now_ms(now: Optional[datetime] = None) -> int:
    """Timestamp atual em milissegundos (UTC)."""
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return int(now.timestamp() * 1000)


def _fetch_signals_count(conn: sqlite3.Connection, start_ms: int, end_ms: int, domain: str) -> int:
    """Conta sinais no período para um domínio.

    Liga signals -> decisions -> journal dl_decision para filtrar por domain.
    Filtra por cut_epoch E origem.
    """
    cut_epoch = read_cut_signal_id(conn)
    # Pega decision_ids do domínio no período via journal
    decision_rows = conn.execute(
        """
        SELECT json_extract(payload, '$.decision_id') FROM journal
        WHERE kind = 'dl_decision'
          AND json_extract(payload, '$.domain') = ?
          AND ts >= ? AND ts <= ?
          AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
        """,
        (domain, start_ms, end_ms, cut_epoch, cut_epoch),
    ).fetchall()

    decision_ids = [str(r[0]) for r in decision_rows if r[0] is not None]
    if not decision_ids:
        return 0

    placeholders = ",".join("?" * len(decision_ids))
    row = conn.execute(
        f"""
        SELECT COUNT(DISTINCT s.id) FROM signals s
        JOIN decisions d ON d.signal_id = s.id
        WHERE d.id IN ({placeholders})
        """,
        decision_ids,
    ).fetchone()
    return row[0] if row else 0


def _fetch_decisions_stats(conn: sqlite3.Connection, start_ms: int, end_ms: int, domain: str) -> dict:
    """Busca estatísticas de decisões no período para um domínio.

    Filtra por cut_epoch E origem.
    """
    cut_epoch = read_cut_signal_id(conn)
    rows = conn.execute(
        """
        SELECT payload FROM journal
        WHERE kind = 'dl_decision'
          AND json_extract(payload, '$.domain') = ?
          AND ts >= ? AND ts <= ?
          AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
        ORDER BY ts
        """,
        (domain, start_ms, end_ms, cut_epoch, cut_epoch),
    ).fetchall()

    total = 0
    approved = 0
    vetoed = 0
    skipped = 0
    errors = 0
    by_mode = {}

    for row in rows:
        try:
            payload = json.loads(row[0])
        except json.JSONDecodeError:
            continue
        total += 1
        result = payload.get("final_result", "error")
        if result == "approved":
            approved += 1
        elif result == "vetoed":
            vetoed += 1
        elif result == "skipped":
            skipped += 1
        else:
            errors += 1
        mode = payload.get("mode", "unknown")
        # Validar mode contra modos conhecidos; desconhecido -> rotula como "desconhecido"
        known_modes = {"observe", "suggest", "autonomous_demo"}
        if mode not in known_modes:
            mode = "desconhecido"
        by_mode[mode] = by_mode.get(mode, 0) + 1

    return {
        "total": total,
        "approved": approved,
        "vetoed": vetoed,
        "skipped": skipped,
        "errors": errors,
        "by_mode": by_mode,
    }


def _fetch_orders_stats(conn: sqlite3.Connection, start_ms: int, end_ms: int, domain: str) -> dict:
    """Busca estatísticas de ordens demo no período para um domínio.

    Liga orders -> decisions -> journal dl_decision para filtrar por domain.
    Filtra por cut_epoch E origem.
    NUNCA stake*payout como PnL real — sem prova => null.
    """
    cut_epoch = read_cut_signal_id(conn)
    # Primeiro pega decision_ids do domínio no período
    decision_rows = conn.execute(
        """
        SELECT json_extract(payload, '$.decision_id') FROM journal
        WHERE kind = 'dl_decision'
          AND json_extract(payload, '$.domain') = ?
          AND ts >= ? AND ts <= ?
          AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
        """,
        (domain, start_ms, end_ms, cut_epoch, cut_epoch),
    ).fetchall()

    decision_ids = [str(r[0]) for r in decision_rows if r[0] is not None]
    if not decision_ids:
        return {"total": 0, "won": 0, "lost": 0, "open": 0, "win_rate": 0.0}

    placeholders = ",".join("?" * len(decision_ids))
    rows = conn.execute(
        f"""
        SELECT status FROM orders
        WHERE decision_id IN ({placeholders})
        """,
        decision_ids,
    ).fetchall()

    total = 0
    won = 0
    lost = 0
    open_count = 0
    for row in rows:
        status = row[0]
        total += 1
        if status == "won":
            won += 1
        elif status == "lost":
            lost += 1
        elif status == "open":
            open_count += 1

    win_rate = won / (won + lost) if (won + lost) > 0 else 0.0
    return {"total": total, "won": won, "lost": lost, "open": open_count, "win_rate": win_rate}


def _fetch_funnel_cuts(conn: sqlite3.Connection, start_ms: int, end_ms: int, domain: str) -> dict:
    """Cortes do funil (dl_cut) do dominio, por motivo.

    O corte nao carrega dominio: so conta se o signal_id do corte pertence a uma
    dl_decision do mesmo dominio. Cortes sem signal_id ou sem decisao ligada
    nao entram em nenhum modo (nunca misturar dominios).
    Filtra por cut_epoch E origem.
    
    Quando PROVENANCE_CONFIG.ENABLED=False (padrão), retorna contagens com
    rótulo genérico em vez do reason livre, pois texto livre sem fonte
    versionada não deve ser renderizado.
    """
    cut_epoch = read_cut_signal_id(conn)
    sig_rows = conn.execute(
        """
        SELECT DISTINCT json_extract(payload, '$.signal_id') FROM journal
        WHERE kind = 'dl_decision' AND json_extract(payload, '$.domain') = ?
          AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
        """,
        (domain, cut_epoch, cut_epoch),
    ).fetchall()
    signal_ids = {r[0] for r in sig_rows if r[0] is not None}
    rows = conn.execute(
        """
        SELECT payload FROM journal
        WHERE kind = 'dl_cut' AND ts >= ? AND ts <= ?
          AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
        """,
        (start_ms, end_ms, cut_epoch, cut_epoch),
    ).fetchall()
    counts: dict = {}
    for row in rows:
        try:
            p = json.loads(row[0])
        except json.JSONDecodeError:
            continue
        _sid = p.get("signal_id")
        if _sid in signal_ids and (cut_epoch == 0 or (isinstance(_sid, int) and _sid > cut_epoch)):
            reason = str(p.get("reason", "desconhecido"))
            # PROVENANCE OFF: não expõe reason livre, usa rótulo genérico
            validated = DecisionLogger(conn)._has_registered_provenance(
                reason, {ProvenanceType.CUT_REASON}, p.get("provenance"))
            label = reason if validated else "corte (motivo indisponível)"
            counts[label] = counts.get(label, 0) + 1
    return counts


CUT_REASON_MAX_LEN = 200  # cap do motivo validado renderizado no painel


def _cut_scalar_id(value):
    """ID escalar exato de um corte: int (nunca bool) ou None.

    Qualquer outro shape (str, list, dict, float) vira None: IDs de shape
    arbitrario nao sao repassados a resposta do painel.
    """
    return value if type(value) is int else None


def fetch_recent_cuts(conn: sqlite3.Connection, limit: int = 10) -> list:
    """Ultimos cortes do funil (dl_cut), mais novos primeiro. SOMENTE LEITURA.

    Telemetria do painel: log visivel do motivo de cada veto. Lista crua do
    funil inteiro, sem agrupar por dominio (a regra de dominio dos relatorios
    nao se aplica a uma lista recente). Filtra por cut_epoch como os demais
    leitores. Endurecimento de saida (review Dev A, 12/11):
      - SQL exige json_valid(payload): um registro com JSON invalido nao
        derruba a query (json_extract) nem esconde os validos com epoch>0.
      - payload JSON valido mas nao-dict ([], null, 1, "text") e ignorado
        explicitamente (payload.get so existe em dict).
      - quarentena (epoch>0): so atravessa signal_id JSON integer exato com
        valor > epoch (string/dict/list/bool/float/None ficam de fora — em
        SQLite, TEXT>INTEGER por classe de tipo, o que admitiria impostores).
      - estagio sai por allowlist FUNNEL_STAGES; fora dela, "desconhecido".
      - cycle_id/signal_id sao int exato (nunca bool) ou None; outro shape
        vira None.
      - motivo livre so sai com proveniencia validada e com cap de tamanho;
        caso contrario, rotulo generico.
    Nunca inclui details (pode carregar contexto interno) nem segredos.
    """
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit invalido (1..100, inteiro)")
    cut_epoch = read_cut_signal_id(conn)
    rows = conn.execute(
        """
        SELECT ts, payload FROM journal
        WHERE kind = 'dl_cut'
          AND json_valid(payload)
          AND (? = 0 OR (json_type(payload, '$.signal_id') = 'integer'
                         AND json_extract(payload, '$.signal_id') > ?))
        ORDER BY ts DESC, rowid DESC LIMIT ?
        """,
        (cut_epoch, cut_epoch, limit),
    ).fetchall()
    logger = DecisionLogger(conn)
    items = []
    for ts, raw in rows:
        payload = json.loads(raw)  # json_valid garante parse; pode ser nao-dict
        if not isinstance(payload, dict):
            continue
        raw_reason = payload.get("reason")
        reason = raw_reason if isinstance(raw_reason, str) and raw_reason else "desconhecido"
        provenance = payload.get("provenance")
        if not isinstance(provenance, dict):
            provenance = None
        validated = logger._has_registered_provenance(
            reason, {ProvenanceType.CUT_REASON}, provenance)
        motivo = reason[:CUT_REASON_MAX_LEN] if validated else "corte (motivo indisponível)"
        stage = payload.get("stage")
        estagio = stage if isinstance(stage, str) and stage in FUNNEL_STAGES else "desconhecido"
        items.append({
            "ts": int(ts),
            "estagio": estagio,
            "motivo": motivo,
            "cycle_id": _cut_scalar_id(payload.get("cycle_id")),
            "signal_id": _cut_scalar_id(payload.get("signal_id")),
        })
    return items


def _fetch_avg_confidence(conn: sqlite3.Connection, start_ms: int, end_ms: int, domain: str) -> Optional[float]:
    """Calcula confiança média no período para um domínio.

    Filtra por cut_epoch E origem.
    """
    cut_epoch = read_cut_signal_id(conn)
    rows = conn.execute(
        """
        SELECT json_extract(payload, '$.score') FROM journal
        WHERE kind = 'dl_confidence'
          AND json_extract(payload, '$.domain') = ?
          AND ts >= ? AND ts <= ?
          AND (? = 0 OR json_extract(payload, '$.decision_id') IN
               (SELECT id FROM decisions WHERE signal_id > ?))
        """,
        (domain, start_ms, end_ms, cut_epoch, cut_epoch),
    ).fetchall()

    scores = [r[0] for r in rows if r[0] is not None]
    if not scores:
        return None
    return sum(scores) / len(scores)


def _fetch_price_structure_counts(conn: sqlite3.Connection, start_ms: int, end_ms: int, domain: str) -> dict:
    """Conta estruturas de preço (dl_structure) no período.

    dl_structure não tem domain direto, mas tem symbol. Contamos todos no período.
    Filtra por cut_epoch E origem via signal_id.
    """
    cut_epoch = read_cut_signal_id(conn)
    rows = conn.execute(
        """
        SELECT payload FROM journal
        WHERE kind = 'dl_structure'
          AND ts >= ? AND ts <= ?
          AND (? = 0 OR COALESCE(json_extract(payload, '$.signal_id'), 0) > ?)
        """,
        (start_ms, end_ms, cut_epoch, cut_epoch),
    ).fetchall()

    from engine.data.market_domain import MarketDomain, get_default_symbols
    domain_symbols = get_default_symbols(MarketDomain(domain))
    total = 0
    pivots = 0
    fvgs = 0
    breaks = 0
    for row in rows:
        try:
            payload = json.loads(row[0])
        except json.JSONDecodeError:
            continue
        if payload.get("symbol") not in domain_symbols:
            continue  # estrutura de outro dominio nunca entra neste modo
        total += 1
        pivots += payload.get("pivots_count", 0)
        fvgs += payload.get("fvgs_count", 0)
        breaks += payload.get("breaks_count", 0)

    return {
        "count": total,
        "pivots": pivots,
        "fvgs": fvgs,
        "breaks": breaks,
    }


def _format_period_label(start_ms: int, end_ms: int) -> str:
    """Formata rótulo do período em português (UTC)."""
    start = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc)
    end = datetime.fromtimestamp(end_ms / 1000, tz=timezone.utc)
    return f"{start.strftime('%d/%m %H:%M')}–{end.strftime('%H:%M')} UTC"


def _fmt_pct(value: float) -> str:
    return f"{value:.1%}"


def _fmt_rate(won: int, lost: int) -> str:
    total = won + lost
    if total == 0:
        return "sem dados"
    return f"{won}/{total} ({won/total:.1%})"


def build_period_report(
    conn: sqlite3.Connection,
    hours: int = 8,
    now: Optional[datetime] = None,
    *,
    include_weekly: bool = False,
) -> str:
    """Constrói relatório periódico curto em português (cabe no WhatsApp).

    Args:
        conn: Conexão SQLite.
        hours: Janela em horas (padrão 8).
        now: Timestamp de referência (UTC). Se None, usa agora.
        include_weekly: Se True, inclui reflexão semanal consolidada (W9).

    Returns:
        String formatada em português, curta.
    """
    end_ms = _now_ms(now)
    start_ms = end_ms - hours * 3600 * 1000

    period_label = _format_period_label(start_ms, end_ms)

    # Modo unico: binary
    modes = ["binary"]
    mode_labels = {"binary": "BINÁRIO"}

    lines = []
    lines.append(f"📊 Relatório {hours}h ({period_label}) — SOMBRA/DEMO")
    lines.append("")

    any_data = False

    for mode in modes:
        label = mode_labels[mode]

        # Sinais
        signals = _fetch_signals_count(conn, start_ms, end_ms, mode)

        # Decisões
        dec_stats = _fetch_decisions_stats(conn, start_ms, end_ms, mode)

        # Ordens demo
        ord_stats = _fetch_orders_stats(conn, start_ms, end_ms, mode)

        # Funil (cortes)
        cuts = _fetch_funnel_cuts(conn, start_ms, end_ms, mode)

        # Confiança média
        avg_conf = _fetch_avg_confidence(conn, start_ms, end_ms, mode)

        # Estrutura de preço
        price_struct = _fetch_price_structure_counts(conn, start_ms, end_ms, mode)

        # Validação fora da amostra (W2 versionado)
        validation = validate_all_modes(conn, min_test_samples=100)
        val_report = validation[mode]

        # Verifica se há qualquer dado neste modo
        has_data = (
            signals > 0
            or dec_stats["total"] > 0
            or ord_stats["total"] > 0
            or avg_conf is not None
            or price_struct["count"] > 0
            or val_report.total_decisions > 0
        )

        if not has_data:
            lines.append(f"[{label}] sem dados")
            lines.append("")
            continue

        any_data = True

        lines.append(f"[{label}]")

        # Sinais
        signals_line = f"  Sinais: {signals if signals > 0 else 'sem dados'}"
        # PROVENANCE OFF: contagem de sinais rotulada LOCAL
        if not PROVENANCE_CONFIG.ENABLED and signals > 0:
            signals_line += " (LOCAL)"
        lines.append(signals_line)

        # Decisões
        if dec_stats["total"] > 0:
            dec_line = (
                f"  Decisões: {dec_stats['total']} "
                f"(✅{dec_stats['approved']} ❌{dec_stats['vetoed']} ⏭️{dec_stats['skipped']} 💥{dec_stats['errors']})"
            )
            # PROVENANCE OFF: contagem de decisões rotulada LOCAL
            if not PROVENANCE_CONFIG.ENABLED:
                dec_line += " (LOCAL)"
            lines.append(dec_line)
            if dec_stats["by_mode"]:
                modes_str = ", ".join(f"{k}={v}" for k, v in sorted(dec_stats["by_mode"].items()))
                lines.append(f"    Por modo: {modes_str}")
        else:
            lines.append("  Decisões: sem dados")

        # Ordens demo
        if ord_stats["total"] > 0:
            ord_line = (
                f"  Ordens demo: {ord_stats['total']} "
                f"({_fmt_rate(ord_stats['won'], ord_stats['lost'])})"
                f"{' 🔓' + str(ord_stats['open']) if ord_stats['open'] else ''}"
            )
            # PROVENANCE OFF: contagem de ordens rotulada LOCAL
            if not PROVENANCE_CONFIG.ENABLED:
                ord_line += " (LOCAL)"
            lines.append(ord_line)
        else:
            lines.append("  Ordens demo: sem dados")

        # Funil (cortes)
        if cuts:
            top_cuts = sorted(cuts.items(), key=lambda x: -x[1])[:3]
            cuts_str = ", ".join(f"{k}={v}" for k, v in top_cuts)
            # PROVENANCE OFF: contagens rotuladas como LOCAIS
            provenance_suffix = " (LOCAL)" if not PROVENANCE_CONFIG.ENABLED else ""
            lines.append(f"  Funil (cortes){provenance_suffix}: {cuts_str}")
        else:
            lines.append("  Funil (cortes): sem dados")

        # Confiança média
        if avg_conf is not None:
            conf_line = f"  Confiança média: {avg_conf:.1f}/100"
            # PROVENANCE OFF: confiança média rotulada LOCAL
            if not PROVENANCE_CONFIG.ENABLED:
                conf_line += " (LOCAL)"
            lines.append(conf_line)
        else:
            lines.append("  Confiança média: sem dados")

        # Validação fora da amostra (resumo curto)
        if val_report.total_decisions > 0:
            cal_status = "✅ CALIBRADO" if val_report.calibrated else "❌ NÃO CALIBRADO"
            lines.append(f"  Validação: {val_report.total_decisions} decisões, teste={val_report.test_count}, Brier={val_report.brier_score:.4f} — {cal_status}")
            if not val_report.calibrated:
                # PROVENANCE OFF: não renderiza val_report.reason (texto livre sem fonte versionada)
                # No immutable source reference is supplied by this result.
                lines.append("    ⚠️ motivo indisponível")
        else:
            lines.append("  Validação: sem amostra — NÃO CALIBRADO")

        # Estrutura de preço
        if price_struct["count"] > 0:
            struct_line = (
                f"  Estrutura: {price_struct['count']} amostras "
                f"(pivôs={price_struct['pivots']} FVG={price_struct['fvgs']} breaks={price_struct['breaks']})"
            )
            # PROVENANCE OFF: contagem de estrutura rotulada LOCAL
            if not PROVENANCE_CONFIG.ENABLED:
                struct_line += " (LOCAL)"
            lines.append(struct_line)
        else:
            lines.append("  Estrutura: sem dados")

        # Avisos de falta de amostra
        warnings = []
        if signals == 0:
            warnings.append("sem sinais")
        if dec_stats["total"] == 0:
            warnings.append("sem decisões")
        if ord_stats["total"] == 0:
            warnings.append("sem ordens demo")
        if avg_conf is None:
            warnings.append("sem confiança")
        if val_report.total_decisions == 0 or val_report.test_count < 100:
            warnings.append("validação sem amostra mínima")
        if price_struct["count"] == 0:
            warnings.append("sem estrutura")

        if warnings:
            lines.append(f"  ⚠️ Avisos: {', '.join(warnings)}")

        lines.append("")

    # W9: Inclui reflexão semanal se solicitado
    if include_weekly:
        logger = DecisionLogger(conn)
        weekly = logger.consolidate_period(now)
        lines.append("---")
        lines.append(weekly.text)
        lines.append("")

    if not any_data:
        lines.append("Nenhum dado no período.")

    # Remove última linha vazia se houver
    while lines and lines[-1] == "":
        lines.pop()

    return text_with_read_warning("\n".join(lines))


if __name__ == "__main__":
    # Teste rápido offline
    import tempfile
    from engine.storage.db import connect

    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as f:
        db_path = f.name

    conn = connect(db_path)
    # Insere estado inicial
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running', '1')")
    conn.commit()

    print("=== Teste com banco vazio ===")
    print(build_period_report(conn, hours=8))
    print("\n=== Teste com reflexão semanal ===")
    print(build_period_report(conn, hours=8, include_weekly=True))
    print("\n=== Fim ===")

    conn.close()


def _hunter_scalar_int(value):
    """Epochs/timeframe escalares exatos: int (nunca bool) ou None."""
    return value if type(value) is int else None


def _hunter_epoch_sane(value):
    """Epoch no perfil válido do writer: int exato, 0 < e <= HUNTER_EPOCH_MAX."""
    from engine.signals.hunter import HUNTER_EPOCH_MAX
    return value if type(value) is int and 0 < value <= HUNTER_EPOCH_MAX else None


def fetch_recent_hunter_observations(conn: sqlite3.Connection, limit: int = 10) -> list:
    """Ultimas observacoes do cacador (hunter_observation), mais novas primeiro.
    SOMENTE LEITURA. Telemetria do painel: varredura shadow-only dos 25 pares
    reais (nao vota, nao marca setup). Endurecimento no padrao fetch_recent_cuts:
      - SQL exige json_valid(payload): JSON invalido nao derruba nem esconde.
      - payload nao-dict ignorado explicitamente.
      - symbol sai por allowlist do universo 20261112; fora dela, "desconhecido".
      - pattern sai por allowlist HUNTER_PATTERNS; fora dela, "desconhecido".
      - epochs/timeframe sao int exato (nunca bool) ou None.
      - level e float finito ou None.
    Nunca inclui texto livre (observacao nao tem reason) nem detalhes internos.
    """
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit invalido (1..100, inteiro)")
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
    from engine.signals.hunter import (
        HUNTER_EPOCH_MAX,
        HUNTER_GRANULARITY_S,
        HUNTER_PATTERNS,
        _hunter_level_valid,
    )
    rows = conn.execute(
        """
        SELECT ts, payload FROM journal
        WHERE kind = 'hunter_observation'
          AND json_valid(payload)
        ORDER BY ts DESC, rowid DESC LIMIT ?
        """,
        (limit,),
    ).fetchall()
    items = []
    for ts, raw in rows:
        payload = json.loads(raw)  # json_valid garante parse; pode ser nao-dict
        if not isinstance(payload, dict):
            continue
        symbol = payload.get("symbol")
        pattern = payload.get("pattern")
        level = payload.get("level")
        if not _hunter_level_valid(level):
            level = None
        timeframe = payload.get("timeframe_s")
        if type(timeframe) is not int or timeframe != HUNTER_GRANULARITY_S:
            timeframe = None
        items.append({
            "ts": int(ts),
            "par": symbol if isinstance(symbol, str) and symbol in FOREX_UNIVERSE_20261112 else "desconhecido",
            "padrao": pattern if isinstance(pattern, str) and pattern in HUNTER_PATTERNS else "desconhecido",
            "timeframe_s": timeframe,
            "observado_epoch": _hunter_epoch_sane(payload.get("observed_epoch")),
            "level": level,
        })
    return items
