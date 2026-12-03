"""F2: medidor de acerto por flag (consome episodio_flags). SOMENTE LEITURA.

Para cada flag registrada em episodio_flags, compara as operacoes liquidadas
dos episodios com a flag LIGADA contra as com a flag DESLIGADA: n, acertos,
taxa, EV medio e IC de Wilson. O episodio_id registrado deve ser a
idempotency_key da ordem (convencao a ser fixada no wiring da F4; episodio
sem ordem liquidada nao entra). Tabela ausente (banco sem a migracao v2) =>
resultado vazio, sem erro: o medidor nunca muda comportamento do runner.
"""
from __future__ import annotations

import math
import sqlite3
from pathlib import Path
from typing import Dict, List

from engine.ops.linkguard import is_link
from engine.storage.medidor_estatistica import resumo


def _ro(db_path) -> sqlite3.Connection:
    p = Path(db_path)
    if any(is_link(q) for q in (p, *p.parents)):
        raise ValueError('symlink_forbidden')
    if not p.is_file():
        raise ValueError('database_required')
    conn = sqlite3.connect('file:' + str(p) + '?mode=ro', uri=True, timeout=2)
    conn.execute('PRAGMA query_only=ON')
    conn.execute('PRAGMA busy_timeout=3000')
    return conn


def le_operacoes_com_flags(conn: sqlite3.Connection) -> List[dict]:
    """[{episodio_id, flag, ativa, profit}] das ordens liquidadas com flag
    registrada. Sem a tabela episodio_flags => []."""
    existe = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='episodio_flags'"
    ).fetchone()
    if not existe:
        return []
    rows = conn.execute(
        "SELECT oi.idempotency_key, ef.flag, ef.ativa, oi.settle_profit "
        "FROM order_intents oi JOIN episodio_flags ef "
        "ON ef.episodio_id = oi.idempotency_key "
        "WHERE oi.state = 'settled' AND oi.settle_profit IS NOT NULL").fetchall()
    out = []
    for key, flag, ativa, profit in rows:
        try:
            p = float(profit)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(p):
            continue
        out.append({'episodio_id': key, 'flag': flag,
                    'ativa': bool(ativa), 'profit': p})
    return out


def medidor_por_flag(ops: List[dict]) -> Dict[str, dict]:
    """{flag: {'ligada': {...}, 'desligada': {...}}}; cada lado com n,
    acertos, taxa, ev, ic_inf, ic_sup. Empate/zero conta como erro (mesma
    regra do medidor_acerto: win so se profit > 0)."""
    acc: Dict[str, Dict[str, list]] = {}
    for op in ops:
        lado = 'ligada' if op['ativa'] else 'desligada'
        acc.setdefault(op['flag'], {'ligada': [], 'desligada': []})[lado].append(op['profit'])
    out = {}
    for flag in sorted(acc):
        out[flag] = {}
        for lado, lucros in acc[flag].items():
            n = len(lucros)
            r = resumo(sum(1 for x in lucros if x > 0), n)
            r['ev'] = (sum(lucros) / n) if n else None
            out[flag][lado] = r
    return out


def ler_medidor_por_flag(db_path) -> dict:
    """Leitura sob demanda (readonly) para rota/pulso. Falha de banco =>
    estrutura vazia com 'erro' (nunca levanta para o chamador)."""
    try:
        conn = _ro(db_path)
        try:
            ops = le_operacoes_com_flags(conn)
        finally:
            conn.close()
        return {'schema_version': 1, 'flags': medidor_por_flag(ops),
                'total_ops_com_flag': len({o['episodio_id'] for o in ops})}
    except (sqlite3.Error, OSError, ValueError) as exc:
        return {'schema_version': 1, 'flags': {}, 'total_ops_com_flag': 0,
                'erro': type(exc).__name__}
