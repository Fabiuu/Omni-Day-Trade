"""Ops liquidadas do journal para o aprendizado par×hora (itens 3+10).

Leitura SOMENTE: devolve as operacoes liquidadas no formato que
engine.data.par_hora_bloqueio.avalia espera ({'decided_at' (epoch em
segundos), 'symbol', 'result' ('win'/'loss'), 'profit' (float)}), para
alimentar o ciclo em sombra (par_hora_sombra_ciclo). Mesma juncao
PROVADA de engine/storage/relatorio_breakeven.le_operacoes
(order_intents JOIN decisions JOIN signals, state='settled').

A hora do grupo vem de created_ms (a decisao), nao de settle_epoch:
o bloqueio e por par×hora DA DECISAO. Lucro e o settle_profit
(positivo = win); sem lucro valido a op fica fora (nunca inventa).

Fail-closed: conexao invalida, tabela ausente, linha invalida ou
qualquer erro de leitura = [] (o ciclo segue sem aprendizado, nunca
quebra a borda). NADA aqui escreve no banco nem muda estado.
"""
import math
import sqlite3

_SQL = (
    "SELECT oi.created_ms, s.symbol, oi.settle_profit "
    "FROM order_intents oi "
    "JOIN decisions d ON d.id = oi.decision_id "
    "JOIN signals s ON s.id = d.signal_id "
    "WHERE oi.state = 'settled' AND oi.settle_profit IS NOT NULL"
)


def ops_liquidadas(conn):
    """Lista de ops liquidadas do journal, na ordem do banco.

    `conn` e uma conexao sqlite3 (a do runner, ja com a conta certa;
    nao ha filtro de conta aqui porque a conexao ja e da conta).
    Retorna [] quando nao ha ops ou a leitura falha."""
    if not isinstance(conn, sqlite3.Connection):
        return []
    try:
        rows = conn.execute(_SQL).fetchall()
    except Exception:
        return []
    ops = []
    for created_ms, symbol, profit in rows:
        try:
            if type(symbol) is not str or not symbol:
                continue
            p = float(profit)
            if not math.isfinite(p):
                continue
            decided_at = int(created_ms) // 1000
        except (TypeError, ValueError, OverflowError):
            continue
        ops.append({'decided_at': decided_at, 'symbol': symbol,
                    'result': 'win' if p > 0 else 'loss', 'profit': p})
    return ops
