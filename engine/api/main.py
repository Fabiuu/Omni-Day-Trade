"""API leve do painel, com consultas diretas ao SQLite."""
from __future__ import annotations

import contextlib
import contextvars
import json
import os
import re
import sqlite3
import time
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from engine.risk.manager import DayState, RiskLimits, discipline_reminder
from engine.storage.db import connect, set_engine_state
from engine.agents.scoreboard import Scoreboard, EvaluationScope
from engine.agents.speech_balloons import balloons_from_vote_rows
from engine.models import Regime
from engine.agents.confidence_validation import validate_all_modes
from engine.reporting import build_period_report

app = FastAPI(title="Omni Day Trade (demo)")
DB_PATH = os.getenv("OMNIDAYT_DB", "data/omnidayt.db")
runtime = {"running": True, "mode": "observe", "limits": RiskLimits()}

# v22n f9f (Driver 05:32): override de conexao por CONTEXTO para a
# API readonly do painel de ensaio. Cada requisicao ve a SUA conexao
# ro; nao ha global mutavel, requisicoes paralelas nao interferem e
# NUNCA ha connect() RW durante o override. Padrao None =
# comportamento original inalterado.
_db_override: contextvars.ContextVar = contextvars.ContextVar(
    "omnidayt_db_override", default=None)


def _db():
    fab = _db_override.get()
    if fab is not None:
        return fab()
    return connect(DB_PATH)


_DB_ORIGINAL = _db


@contextlib.contextmanager
def _db_ctx():
    """Como `with _db() as db` (commit/rollback), mas FECHA a conexao que a
    propria API abriu (no Windows o arquivo ficava preso, WinError 32).
    Conexao de override (painel readonly) ou _db trocado em teste nao e
    fechada aqui: pertence a quem a criou."""
    conn = _db()
    proprio = _db_override.get() is None and _db is _DB_ORIGINAL
    try:
        with conn:
            yield conn
    finally:
        if proprio:
            conn.close()


def _day():
    return datetime.now(timezone.utc).date().isoformat()


def _parse_regime(regime: str | None) -> Regime | None:
    if regime is None:
        return None
    try:
        return Regime(regime)
    except ValueError as exc:
        raise HTTPException(422, "Regime inválido") from exc


def _evaluation_scope(view: str):
    if view == "legacy":
        return None
    if view != "focused":
        raise HTTPException(422, "View must be focused or legacy")
    return EvaluationScope("deriv", "synthetic_index", "options", "rise_fall", "R_100", "demo")


def _scope_metadata(view, scope):
    return {"view": view, "evaluation_scope": scope.as_dict() if scope else None}


@app.get("/agents/accuracy")
def agents_accuracy(regime: str | None = None, agent_name: str | None = None, view: str = "focused") -> dict:
    scope = _evaluation_scope(view)
    selected_regime = _parse_regime(regime)
    with _db_ctx() as db:
        scoreboard = Scoreboard(db, scope=scope)
        pairs = set()
        try:
            sql = "SELECT DISTINCT v.agent_name, s.regime FROM votes v JOIN signals s ON s.id=v.signal_id"
            params = []
            if agent_name is not None:
                sql += " WHERE v.agent_name=?"; params.append(agent_name)
            if selected_regime is not None:
                sql += (" AND" if params else " WHERE") + " s.regime=?"; params.append(selected_regime.value)
            pairs.update((row[0], row[1]) for row in db.execute(sql, params))
        except sqlite3.OperationalError as exc:
            # A partially initialized database may not yet contain evidence tables.
            if not any(word in str(exc).lower() for word in ("no such table", "no such column")):
                raise
        if agent_name is not None:
            regimes = [selected_regime] if selected_regime else list(Regime)
            pairs.update((agent_name, item.value) for item in regimes)
        result = []
        for name, regime_value in sorted(pairs):
            item_regime = Regime(regime_value)
            eligible, correct, accuracy = scoreboard.accuracy_stats(name, item_regime)
            _, _, accuracy_7d = scoreboard.accuracy_stats_window(name, item_regime, 7)
            _, _, accuracy_30d = scoreboard.accuracy_stats_window(name, item_regime, 30)
            weight = scoreboard.weight(name, item_regime)
            active = scoreboard.promotion_status(name, item_regime)["active"]
            result.append({"agent_name": name, "regime": regime_value, "eligible": eligible,
                           "correct": correct, "accuracy": accuracy, "weight": weight,
                           "acuracia_7d": accuracy_7d, "acuracia_30d": accuracy_30d,
                           "state": "active" if active else "shadow"})
        return {"agents": result, **_scope_metadata(view, scope)}


@app.get("/agents/promotions")
def agents_promotions(agent_name: str | None = None, regime: str | None = None, view: str = "focused") -> dict:
    scope = _evaluation_scope(view)
    selected_regime = _parse_regime(regime)
    with _db_ctx() as db:
        sql = "SELECT id,kind,payload FROM journal WHERE kind IN ('promotion','demotion') ORDER BY id"
        rows = db.execute(sql).fetchall()
        events = []
        for row in rows:
            try:
                payload = json.loads(row["payload"])
                if not isinstance(payload, dict) or not all(key in payload for key in
                        ("agent_name", "regime", "eligible", "correct", "accuracy")):
                    continue
                if scope is not None and payload.get("evaluation_scope") != scope.as_dict():
                    continue
                name, regime_value = payload["agent_name"], payload["regime"]
                eligible, correct, accuracy = payload["eligible"], payload["correct"], payload["accuracy"]
                if not isinstance(name, str) or not isinstance(regime_value, str):
                    continue
                Regime(regime_value)
                if (isinstance(eligible, bool) or not isinstance(eligible, int) or
                    isinstance(correct, bool) or not isinstance(correct, int) or
                    isinstance(accuracy, bool) or not isinstance(accuracy, (int, float))):
                    continue
                if agent_name is not None and name != agent_name: continue
                if selected_regime is not None and regime_value != selected_regime.value: continue
                events.append({"id": row["id"], "kind": row["kind"], "agent_name": name,
                               "regime": regime_value, "eligible": eligible, "correct": correct,
                               "accuracy": accuracy})
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
        return {"events": events, **_scope_metadata(view, scope)}


def _known_agent_names() -> set[str]:
    """Nomes declarados pelo time padrão da API, inclusive antes do primeiro voto."""
    from engine.agents.analysts import EntryTimerAgent, NewsAnalyst, TechnicalAnalyst, VolatilityAnalyst
    from engine.agents.debaters import ContraAgent, FavorAgent
    from engine.agents.synthesis import SynthesisAgent
    from engine.agents.timemachine import MonteCarloAgent

    return {
        FavorAgent.name, ContraAgent.name,
        *(f"shadow:{agent.name}" for agent in (
            TechnicalAnalyst, VolatilityAnalyst, NewsAnalyst, EntryTimerAgent,
            MonteCarloAgent, SynthesisAgent,
        )),
    }


def _latest_transitions(db, scope=None) -> dict[tuple[str, str], dict]:
    """Lê a última transição válida por par sem consultar ou alterar o motor."""
    try:
        rows = db.execute(
            "SELECT id,kind,payload FROM journal WHERE kind IN ('promotion','demotion') ORDER BY id"
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc).lower() or "no such column" in str(exc).lower():
            return {}
        raise
    latest = {}
    for row in rows:
        try:
            payload = json.loads(row["payload"])
            if not isinstance(payload, dict):
                continue
            if scope is not None and payload.get("evaluation_scope") != scope.as_dict():
                continue
            name, regime_value = payload.get("agent_name"), payload.get("regime")
            if not isinstance(name, str) or not name.strip() or not isinstance(regime_value, str):
                continue
            if Regime(regime_value) is None:
                continue
            latest[(name, regime_value)] = {
                "id": row["id"], "kind": row["kind"], "payload": payload,
            }
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
    return latest


def _resumo_relatorio(agents: list[dict]) -> str:
    eligible = [item for item in agents if item["eligible_7d"] >= 30]
    if len(eligible) < 2:
        return "Amostra mínima insuficiente para destacar melhor e pior agente em 7 dias."

    # Nome legível sem controles, marcação ou caracteres que alterem a frase.
    def safe_name(value: str) -> str:
        return re.sub(r"[^A-Za-z0-9_:-]", "_", value)[:80] or "agente"

    ordered = sorted(eligible, key=lambda item: (item["acuracia_7d"], item["agent_name"], item["regime"]))
    worst, best = ordered[0], ordered[-1]

    def detail(item: dict) -> str:
        return (f"{safe_name(item['agent_name'])} ({safe_name(item['regime'])}), "
                f"{item['acuracia_7d']:.0%} em {item['eligible_7d']} casos")

    return f"Destaques em 7 dias: melhor {detail(best)}; pior {detail(worst)}."


@app.get("/agents/relatorio-diario")
def agents_relatorio_diario(view: str = "focused") -> dict:
    """Relatório somente leitura, foco R_100 DEMO; legado apenas por opção explícita."""
    scope = _evaluation_scope(view)
    with _db_ctx() as db:
        scoreboard = Scoreboard(db, scope=scope)
        pairs: set[tuple[str, str]] = set()
        try:
            rows = db.execute(
                "SELECT DISTINCT v.agent_name,s.regime FROM votes v "
                "JOIN signals s ON s.id=v.signal_id"
            ).fetchall()
            for row in rows:
                if isinstance(row["agent_name"], str) and isinstance(row["regime"], str):
                    try:
                        Regime(row["regime"])
                    except ValueError:
                        continue
                    pairs.add((row["agent_name"], row["regime"]))
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc).lower() and "no such column" not in str(exc).lower():
                raise

        known_agents = _known_agent_names()
        pairs.update((name, regime.value) for name in known_agents for regime in Regime)
        transitions = _latest_transitions(db, scope)
        pairs.update(transitions)
        result = []
        for name, regime_value in sorted(pairs):
            regime = Regime(regime_value)
            eligible, correct, accuracy = scoreboard.accuracy_stats(name, regime)
            eligible_7d, _, accuracy_7d = scoreboard.accuracy_stats_window(name, regime, 7)
            _, _, accuracy_30d = scoreboard.accuracy_stats_window(name, regime, 30)
            transition = transitions.get((name, regime_value))
            result.append({
                "agent_name": name, "regime": regime_value,
                "eligible": eligible, "correct": correct, "accuracy": accuracy,
                "acuracia_7d": accuracy_7d, "acuracia_30d": accuracy_30d,
                "state": "active" if transition and transition["kind"] == "promotion" else "shadow",
                "ultima_transicao": transition,
                # Contagem auxiliar privada usada somente para compor o resumo.
                "eligible_7d": eligible_7d,
            })
        summary = _resumo_relatorio(result)
        for item in result:
            item.pop("eligible_7d")
        return {"agents": result, "resumo": summary, **_scope_metadata(view, scope)}


@app.get("/status")
def status() -> dict:
    with _db_ctx() as db:
        today = int(time.time()) - int(time.time()) % 86400
        rows = db.execute("SELECT COUNT(*), COALESCE(SUM(CASE WHEN status='won' THEN 1 ELSE 0 END),0) FROM orders WHERE epoch_open >= ?", (today,)).fetchone()
        loss = db.execute("SELECT COALESCE(SUM(-buy_price),0) FROM orders WHERE status='lost' AND epoch_open >= ?", (today,)).fetchone()[0]
        used = int(rows[0])
        # Lê running do SQLite (fonte de verdade)
        row = db.execute("SELECT value FROM engine_state WHERE key='running'").fetchone()
        running = bool(int(row[0])) if row else runtime["running"]
    limits = runtime["limits"]
    return {"running": running, "mode": runtime["mode"], "trades_today": used,
            "wins_today": int(rows[1]), "daily_loss": float(loss),
            "remaining": {"trades": max(0, limits.max_trades_per_day-used),
                          "daily_loss": max(0.0, limits.max_daily_loss_pct-float(loss))}}


@app.get("/live")
def live() -> dict:
    with _db_ctx() as db:
        row = db.execute("SELECT d.id,d.direction,d.approved,d.reasons,s.symbol,s.regime,s.epoch FROM decisions d JOIN signals s ON s.id=d.signal_id ORDER BY d.id DESC LIMIT 1").fetchone()
        if row is None:
            return {"operation": None, "for": [], "against": [],
                    "speech_balloons": []}
        votes = db.execute("SELECT agent_name,approve,confidence,rationale,signal_id FROM votes WHERE signal_id=(SELECT signal_id FROM decisions WHERE id=?) ORDER BY id", (row[0],)).fetchall()
        reasons = json.loads(row[3])
        # lote B: baloes vem dos votos reais registrados (verbatim);
        # rationale ausente vira placeholder marcado, nunca fala inventada
        balloons = balloons_from_vote_rows([
            {"agent_name": v[0], "approve": v[1], "confidence": v[2],
             "rationale": v[3], "signal_id": v[4]} for v in votes])
        return {"operation": {"id": row[0], "symbol": row[4], "direction": row[1], "approved": bool(row[2]), "regime": row[5], "epoch": row[6]},
                "for": [{"agent": v[0], "reason": v[3]} for v in votes if v[1]],
                "against": ([{"reason": r} for r in reasons if not row[2]] + [{"agent": v[0], "reason": v[3]} for v in votes if not v[1]]),
                "speech_balloons": [
                    {"agent": b.agent, "text": b.text,
                     "approve": b.approve, "confidence": b.confidence,
                     "signal_id": b.signal_id, "origin": b.origin,
                     "unavailable": b.unavailable} for b in balloons]}


@app.get("/scoreboard")
def scoreboard(view: str = "focused") -> dict:
    scope = _evaluation_scope(view)
    with _db_ctx() as db:
        if scope is None:
            rows = db.execute("SELECT agent_name,regime,wins,losses FROM agent_scores ORDER BY agent_name,regime").fetchall()
            from engine.ops.cut_epoch import read_cut_signal_id
            if read_cut_signal_id(db) > 0:
                # agent_scores e agregado SEM epoch: mistura legado (pre-corte
                # TimesFM/MiroFish). Nao expor contagem/peso bruto como verdade.
                agents = [{"agent": r[0], "scenario": r[1], "weight": None, "wins": None,
                           "losses": None, "quarantined_legacy": True} for r in rows]
            else:
                agents = [{"agent": r[0], "scenario": r[1], "weight": (r[2]/(r[2]+r[3]) if r[2]+r[3] else .5), "wins": r[2], "losses": r[3]} for r in rows]
        else:
            board = Scoreboard(db, scope=scope)
            rows = db.execute("SELECT DISTINCT v.agent_name,s.regime FROM votes v JOIN signals s ON s.id=v.signal_id WHERE s.symbol=? ORDER BY v.agent_name,s.regime",(scope.symbol,)).fetchall()
            agents = []
            for name, regime_value in rows:
                try:
                    regime = Regime(regime_value)
                except ValueError:
                    continue
                eligible, correct, _ = board.accuracy_stats(name, regime)
                agents.append({"agent": name, "scenario": regime_value,
                               "weight": board.weight(name, regime),
                               "wins": correct, "losses": eligible-correct})
        return {"agents": agents, **_scope_metadata(view, scope)}


@app.get("/curve")
def curve(symbol: str = "", hour: int | None = None) -> dict:
    sql = "SELECT d.id,d.stake,o.status,o.buy_price FROM decisions d JOIN signals s ON s.id=d.signal_id LEFT JOIN orders o ON o.decision_id=d.id WHERE d.approved=1"
    params = []
    if symbol:
        sql += " AND s.symbol=?"; params.append(symbol)
    if hour is not None:
        sql += " AND CAST(strftime('%H',s.epoch,'unixepoch') AS INTEGER)=?"; params.append(hour)
    sql += " ORDER BY d.id"
    with _db_ctx() as db:
        rows = db.execute(sql, params).fetchall()
        total = 0.0; points = []
        for r in rows:
            # Legacy orders have no confirmed sell_price/profit. Neither a
            # fixed payout nor approved-decision stake proves realized P&L.
            points.append({"decision_id": r[0], "result": None,
                           "status": "unavailable",
                           "reason": "confirmed_contract_profit_missing"})
        return {"points": points}


@app.post("/stop")
def stop() -> dict:
    runtime["running"] = False
    with _db_ctx() as db:
        set_engine_state(db, "running", "0")
        db.execute("INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)",
                   (time.time_ns()//1_000_000,"stop",json.dumps({"source":"dashboard"})))
    return {"stopped": True, "message": "Motor parado."}


@app.post("/start")
def start() -> dict:
    runtime["running"] = True
    with _db_ctx() as db:
        set_engine_state(db, "running", "1")
        db.execute("INSERT INTO journal(ts,kind,payload) VALUES(?,?,?)",
                   (time.time_ns()//1_000_000,"start",json.dumps({"source":"dashboard"})))
    return {"started": True, "message": "Motor retomado."}


class ModeBody(BaseModel):
    mode: str

class ShadowStructureResponse(BaseModel):
    symbol: str
    epoch: int
    pivots_count: int
    fvgs_count: int
    breaks_count: int
    dashboard: list[dict]


class ShadowConfidenceResponse(BaseModel):
    decision_id: int
    score: int
    componentes: dict[str, float]
    razoes: list[str]
    domain: str
    calibrated: bool
    price_structure: dict | None = None


class ShadowValidationResponse(BaseModel):
    binary: dict


@app.get("/api/shadow/structure")
def shadow_structure(symbol: str, domain: str = "binary") -> dict:
    """Último dl_structure do journal para o símbolo (só símbolos do domínio pedido)."""
    from engine.data.market_domain import MarketDomain, get_default_symbols
    try:
        allowed = get_default_symbols(MarketDomain(domain))
    except ValueError as exc:
        raise HTTPException(422, "Domínio inválido") from exc
    if symbol not in allowed:
        return {"symbol": symbol, "message": "símbolo fora do domínio " + domain}
    with _db_ctx() as db:
        row = db.execute(
            "SELECT id, payload FROM journal WHERE kind = 'dl_structure' AND json_extract(payload, '$.symbol') = ? ORDER BY id DESC LIMIT 1",
            (symbol,),
        ).fetchone()
        if row is None:
            return {"symbol": symbol, "message": "sem dados de estrutura para este símbolo"}
        payload = json.loads(row["payload"])
        return {
            "symbol": payload.get("symbol"),
            "epoch": payload.get("epoch"),
            "pivots_count": payload.get("pivots_count", 0),
            "fvgs_count": payload.get("fvgs_count", 0),
            "breaks_count": payload.get("breaks_count", 0),
            "dashboard": payload.get("dashboard", []),
        }


@app.get("/api/shadow/confidence")
def shadow_confidence(domain: str = "binary") -> dict:
    """Últimos dl_confidence do journal (por decisão)."""
    with _db_ctx() as db:
        rows = db.execute(
            "SELECT id, payload FROM journal WHERE kind = 'dl_confidence' AND json_extract(payload, '$.domain') = ? ORDER BY id DESC LIMIT 50",
            (domain,),
        ).fetchall()
        if not rows:
            return {"entries": [], "message": "sem dados de confiança"}
        entries = []
        for row in rows:
            payload = json.loads(row["payload"])
            entries.append({
                "decision_id": payload.get("decision_id"),
                "score": payload.get("score"),
                "componentes": payload.get("componentes", {}),
                "razoes": payload.get("razoes", []),
                "domain": payload.get("domain"),
                "calibrated": payload.get("calibrated", False),
                "price_structure": payload.get("price_structure"),
            })
        return {"entries": entries}


@app.get("/api/shadow/validation")
def shadow_validation() -> dict:
    """Relatório de validação fora da amostra por modo (binary)."""
    with _db_ctx() as db:
        reports = validate_all_modes(db)
        result = {}
        for mode, report in reports.items():
            result[mode] = {
                "mode": report.mode,
                "total_decisions": report.total_decisions,
                "with_outcome": report.with_outcome,
                "train_count": report.train_count,
                "test_count": report.test_count,
                "bands": [
                    {
                        "band": b.band,
                        "min_conf": b.min_conf,
                        "max_conf": b.max_conf,
                        "count": b.count,
                        "wins": b.wins,
                        "losses": b.losses,
                        "win_rate": b.win_rate,
                        "brier_contrib": b.brier_contrib,
                    }
                    for b in report.bands
                ],
                "brier_score": report.brier_score,
                "calibrated": report.calibrated,
                "reason": report.reason,
                "min_test_samples": report.min_test_samples,
            }
        return result


@app.get("/relatorio-8h")
def relatorio_8h(hours: int = 8) -> dict:
    """Relatório periódico (padrão 8h) — somente leitura, offline.

    Retorna texto curto em português (cabe no WhatsApp) com:
    - Período
    - Por MODO (binary): sinais, decisões, ordens demo, vitórias/derrotas e acerto
    - Funil (cortes por motivo, via daily_summary)
    - Confiança média e relatório de validação fora da amostra com selo "não calibrado" quando calibrated=False
    - Estrutura de preço (contagens dl_structure)
    - Avisos de falta de amostra
    - Marca SOMBRA/DEMO
    """
    with _db_ctx() as db:
        text = build_period_report(db, hours=hours)
    return {"report": text, "hours": hours, "mode": "shadow/demo"}


@app.post("/mode")
def set_mode(body: ModeBody) -> dict:
    if body.mode not in {"observe", "suggest", "autonomous_demo"}:
        raise HTTPException(422, "Modo inválido")
    runtime["mode"] = body.mode
    return {"mode": body.mode}


class LimitsBody(BaseModel):
    max_stake_pct: float = .01
    max_daily_loss_pct: float = .05
    max_consecutive_losses: int = 5
    max_trades_per_day: int = 30
    news_blackout_min: int = 15


@app.post("/limits")
def set_limits(body: LimitsBody) -> dict:
    payload = body.dict()
    new = RiskLimits(**payload)
    if min(new.max_stake_pct,new.max_daily_loss_pct) <= 0 or min(new.max_consecutive_losses,new.max_trades_per_day) < 1 or new.news_blackout_min < 0:
        raise HTTPException(422, "Limites inválidos")
    old = runtime["limits"]
    runtime["limits"] = new
    with _db_ctx() as db:
        streak = 0
        for row in db.execute("SELECT status FROM orders ORDER BY epoch_open DESC,id DESC"):
            if row[0] != "lost":
                break
            streak += 1
    reminder = discipline_reminder(old, new, DayState(consecutive_losses=streak))
    return {"limits": payload, "discipline_reminder": reminder}


@app.get('/forex/status')
def forex_status(symbol: str = 'frxEURUSD') -> dict:
    from engine.storage.forex_status import read_forex_status
    try:
        return read_forex_status(DB_PATH, symbol=symbol, now_epoch=time.time())
    except ValueError as exc:
        if str(exc) == 'invalid_symbol':
            raise HTTPException(422, 'Ativo Forex inválido') from None
        raise HTTPException(503, 'Status Forex indisponível') from None
    except (sqlite3.Error, OSError, TypeError, KeyError):
        raise HTTPException(503, 'Status Forex indisponível') from None


@app.get('/forex/history')
def forex_history() -> dict:
    from engine.storage.forex_demo_state import read_forex_demo_state
    root = os.getenv('OMNIDAYT_FOREX_ROOT')
    if not root:
        raise HTTPException(503, 'Histórico Forex não configurado')
    try:
        return read_forex_demo_state(root, limit=50)
    except (ValueError, sqlite3.Error, OSError, TypeError, KeyError):
        raise HTTPException(503, 'Histórico Forex indisponível') from None
