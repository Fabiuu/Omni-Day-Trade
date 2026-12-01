"""Fila assíncrona de mensagens; transporte fica sob responsabilidade do dono."""
from __future__ import annotations

import asyncio
import json
import hashlib
import time
from dataclasses import dataclass


@dataclass
class AlertQueue:
    queue: asyncio.Queue

    @classmethod
    def create(cls) -> "AlertQueue":
        return cls(asyncio.Queue())

    async def send_alert(self, text: str) -> None:
        await self.queue.put(text)

    async def get(self) -> str:
        return await self.queue.get()


_default_queue = AlertQueue.create()


def _ensure_dedup_table(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS alert_dedup (
        alert_type TEXT NOT NULL, target TEXT NOT NULL, window_s REAL NOT NULL,
        occurrence_id TEXT NOT NULL DEFAULT '', sent_at REAL NOT NULL,
        PRIMARY KEY (alert_type, target, window_s, occurrence_id)
    )""")


def _dedup_seen(conn, alert_type: str, target: str, window_s: float,
                now: float, occurrence_id: str = "") -> bool:
    """Checks a persistent alert key; invalid keys never suppress an alert."""
    if (not isinstance(alert_type, str) or not alert_type.strip()
            or not isinstance(target, str) or not target.strip()
            or isinstance(window_s, bool) or not isinstance(window_s, (int, float))
            or window_s <= 0):
        return False
    _ensure_dedup_table(conn)
    row = conn.execute(
        "SELECT sent_at FROM alert_dedup WHERE alert_type=? AND target=? AND window_s=? AND occurrence_id=?",
        (alert_type.strip(), target.strip(), float(window_s), occurrence_id),
    ).fetchone()
    return row is not None and now - float(row[0]) < window_s


def _mark_dedup(conn, alert_type: str, target: str, window_s: float,
                now: float, occurrence_id: str = "") -> None:
    _ensure_dedup_table(conn)
    conn.execute(
        "INSERT OR REPLACE INTO alert_dedup(alert_type,target,window_s,occurrence_id,sent_at) VALUES(?,?,?,?,?)",
        (alert_type.strip(), target.strip(), float(window_s), occurrence_id, float(now)),
    )
    conn.commit()


async def enqueue_deduplicated(conn, queue: AlertQueue, message: str, *,
                               alert_type: str, target: str, window_s: float,
                               now: float | None = None,
                               occurrence_id: str = "") -> bool:
    """Enqueues once per persistent key/window, recording only successful puts."""
    if (not isinstance(alert_type, str) or not alert_type.strip()
            or not isinstance(target, str) or not target.strip()
            or isinstance(window_s, bool) or not isinstance(window_s, (int, float))
            or window_s <= 0):
        await queue.send_alert(message)
        return True
    instant = time.time() if now is None else now
    if _dedup_seen(conn, alert_type, target, float(window_s), instant, occurrence_id):
        return False
    await queue.send_alert(message)
    _mark_dedup(conn, alert_type, target, float(window_s), instant, occurrence_id)
    return True


async def send_alert(text: str) -> None:
    """Enfileira alerta para integração externa consumir."""
    await _default_queue.send_alert(text)


def format_alert(kind: str, **details) -> str:
    titles = {"limit": "Limite atingido", "connection": "Conexão caída",
              "daily": "Resumo do dia", "weekly": "Relatório semanal"}
    if kind not in titles:
        raise ValueError("Tipo de alerta desconhecido")
    body = "\n".join(f"{key}: {value}" for key, value in details.items())
    return f"{titles[kind]}\n{body}" if body else titles[kind]


async def alert_journal_event(kind: str, payload: str | dict, queue: AlertQueue | None = None,
                             *, conn=None, event_id: int | str | None = None,
                             now: float | None = None) -> bool:
    """Enfileira transições válidas do journal na fila informativa existente.

    Retorna True quando uma promoção/rebaixamento foi enfileirada. O chamador
    continua responsável por observar o journal; nenhum registro é alterado.
    """
    if kind not in {"promotion", "demotion"}:
        return False
    try:
        data = json.loads(payload) if isinstance(payload, str) else payload
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    agent = data.get("agent_name")
    regime = data.get("regime")
    if not isinstance(agent, str) or not agent.strip() or not isinstance(regime, str) or not regime.strip():
        return False
    transition = "promovido" if kind == "promotion" else "rebaixado"
    message = f"Agente {agent.strip()} {transition} no regime {regime.strip()}"
    # Journal identity distinguishes legitimate consecutive transitions.
    # Without an id, payload identity is the best available retry key.
    occurrence = str(event_id) if event_id is not None else hashlib.sha256(
        (payload if isinstance(payload, str) else json.dumps(payload, sort_keys=True)).encode("utf-8")
    ).hexdigest()
    target = f"{agent.strip()}|{regime.strip()}"
    queue = queue or _default_queue
    if conn is not None:
        return await enqueue_deduplicated(conn, queue, message,
                                          alert_type=f"journal_{kind}", target=target,
                                          window_s=1e30, now=now, occurrence_id=occurrence)
    await queue.send_alert(message)
    return True


def find_accuracy_drops(agents) -> list[dict]:
    """Seleciona pares ativos com amostra suficiente e acurácia móvel baixa."""
    selected = []
    for item in agents or ():
        if not isinstance(item, dict) or item.get("state", item.get("active")) not in ("active", True):
            continue
        name, regime = item.get("agent_name"), item.get("regime")
        count = item.get("eligible_7d", item.get("eligible"))
        accuracy = item.get("acuracia_7d", item.get("accuracy"))
        if (not isinstance(name, str) or not name.strip() or not isinstance(regime, str) or not regime.strip()
                or isinstance(count, bool) or not isinstance(count, int) or count < 15
                or isinstance(accuracy, bool) or not isinstance(accuracy, (int, float))
                or not 0 <= accuracy <= 1 or accuracy >= 0.45):
            continue
        selected.append({"agent_name": name.strip(), "regime": regime.strip(),
                         "eligible_7d": count, "acuracia_7d": float(accuracy)})
    return selected


async def observe_accuracy_drops(conn, queue: AlertQueue | None = None, *, now: float | None = None) -> int:
    """Observa acurácia comprovada e enfileira alertas sem alterar estado do motor."""
    from engine.agents.scoreboard import Scoreboard

    queue = queue or _default_queue
    now = time.time() if now is None else now
    # O estado persistido é reconstruído sem chamar is_active (que pode gravar transições).
    try:
        rows = conn.execute("SELECT kind,payload FROM journal WHERE kind IN ('promotion','demotion') ORDER BY id").fetchall()
    except Exception as exc:
        import sqlite3
        if not isinstance(exc, sqlite3.OperationalError):
            raise
        if "no such table" not in str(exc).lower() and "no such column" not in str(exc).lower():
            raise
        return 0
    states = {}
    for row in rows:
        try:
            data = json.loads(row["payload"])
            if isinstance(data, dict) and isinstance(data.get("agent_name"), str) and isinstance(data.get("regime"), str):
                states[(data["agent_name"], data["regime"])] = row["kind"] == "promotion"
        except (TypeError, ValueError, json.JSONDecodeError, AttributeError):
            continue
    board = Scoreboard(conn)
    candidates = []
    for (name, regime), active in states.items():
        if not active:
            continue
        eligible, _, accuracy = board.accuracy_stats_window(name, regime, 7)
        candidates.append({"agent_name": name, "regime": regime, "state": "active",
                           "eligible_7d": eligible, "acuracia_7d": accuracy})
    queued = 0
    for item in find_accuracy_drops(candidates):
        message = (f"Alerta de queda de acurácia: agente {item['agent_name']} | regime {item['regime']} | "
                   f"acurácia de 7 dias {item['acuracia_7d']:.2%} | amostra {item['eligible_7d']} votos elegíveis")
        # Também evita repetição caso o mesmo alerta ainda esteja aguardando consumo da fila.
        pending = message in getattr(queue.queue, "_queue", ())
        target = f"{item['agent_name']}|{item['regime']}"
        if pending:
            continue
        queued += await enqueue_deduplicated(conn, queue, message, alert_type="accuracy_drop",
                                             target=target, window_s=86400, now=now)
    return queued
