"""Medicao por par, hora, direcao e agente (item 2) - analise pura, so leitura.

Le as operacoes liquidadas do banco SQLite do motor (o journal) e gera
o relatorio com os 4 cortes. Nunca escreve no banco, nunca toca no
motor, nunca opera, nunca le segredo. So stdlib; sem rede.

Fontes (todas leitura, todas ja existiam no motor):
- order_intents state='settled' (caminho forex DEMO/ledger atual):
  settle_profit/settle_epoch, ligado por decision_id a decisions ->
  signals para simbolo e direcao. Contrato ja contado pelo journal
  nao entra de novo (dedupe por contract_id).
- journal kind='result' (payload: contract_id, epoch_close, profit,
  won, status), ligado por contract_id a orders -> decisions ->
  signals para simbolo e direcao. E a evidencia canonica do
  settlement: gravada na mesma transacao que liquida a ordem e a
  intencao (engine/execution/executor.py). Origem 'real' (rotulo segue
  o do medidor de acerto: caminho de ordem/ledger, nao papel).
- paper_positions resolved win/loss (origem 'paper', se a tabela
  existir; banco sem paper => so ledger, sem erro): simbolo, direcao,
  payout, outcome, exit_ts. Lucro em stake=1 na convencao TOTAL
  (win = payout-1, loss = -1), mesmo proxy do medidor.
- votes (approve=1) no signal da operacao (so ledger): o corte por
  agente atribui a operacao a cada agente que aprovou o sinal. Paper
  nao tem ligacao com signal, entao nao entra no corte por agente.

Cortes: por_par (simbolo), por_hora (hora UTC do settle/exit),
por_direcao (CALL/PUT), por_agente (nome do agente). Cada balde: n,
wins, losses, win_rate, profit_total, ev (lucro por operacao).
Lucro do ledger e o settle_profit (mesma convencao do medidor);
win = profit > 0 (empate em 0 conta como loss, como no medidor).

Deterministico: mesma entrada => mesma saida (chaves ordenadas, sem
relogio no relatorio, ordem de leitura fixa por id).
"""

import argparse
import json
import math
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1

ORIGEM_LEDGER = "real"
ORIGEM_PAPER = "paper"


class Medicao:
    """Le operacoes liquidadas e computa os 4 cortes. So leitura."""

    def __init__(self, db_path: str):
        self.db_path = Path(db_path)
        for parte in (self.db_path, *self.db_path.parents):
            if parte.is_symlink():
                raise ValueError("symlink_forbidden")
        if not self.db_path.is_file():
            raise ValueError("database_required")

    def _ro(self) -> sqlite3.Connection:
        """Conexao read-only para leitura de dados existentes."""
        conn = sqlite3.connect(
            "file:" + str(self.db_path) + "?mode=ro", uri=True, timeout=2
        )
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=3000")
        return conn

    @staticmethod
    def _extrai_hora(epoch: int) -> int:
        """Hora UTC (0-23) de um epoch em segundos."""
        return datetime.fromtimestamp(epoch, tz=timezone.utc).hour

    def _mapa_agentes(self, conn: sqlite3.Connection) -> dict:
        """signal_id -> [agentes com approve=1]. Tabela ausente => {}."""
        try:
            rows = conn.execute(
                "SELECT signal_id, agent_name FROM votes WHERE approve = 1"
            ).fetchall()
        except sqlite3.Error:
            return {}
        mapa: dict = {}
        for signal_id, agente in rows:
            if type(signal_id) is not int or not agente:
                continue
            mapa.setdefault(signal_id, [])
            if agente not in mapa[signal_id]:
                mapa[signal_id].append(agente)
        return mapa

    def _ler_ledger(self, conn: sqlite3.Connection) -> tuple:
        """Operacoes do journal kind='result' + agentes por signal.

        Retorna (operacoes, ignoradas). Linha sem contract_id, sem
        profit valido, sem epoch_close valido ou sem ordem/sinal
        correspondente e ignorada (fail-closed, contada).
        """
        operacoes = []
        try:
            total = conn.execute(
                "SELECT COUNT(*) FROM journal WHERE kind = 'result'"
            ).fetchone()[0]
            rows = conn.execute(
                "SELECT j.payload, s.id, s.symbol, d.direction"
                " FROM journal j"
                " JOIN orders o"
                "   ON o.contract_id = json_extract(j.payload, '$.contract_id')"
                " JOIN decisions d ON d.id = o.decision_id"
                " JOIN signals s ON s.id = d.signal_id"
                " WHERE j.kind = 'result'"
                " ORDER BY j.id"
            ).fetchall()
        except sqlite3.Error:
            return [], 0, set()
        agentes = self._mapa_agentes(conn)
        vistos = set()
        for payload_txt, signal_id, symbol, direcao in rows:
            try:
                payload = json.loads(payload_txt)
                contract_id = payload["contract_id"]
                profit = float(payload["profit"])
                epoch = int(payload["epoch_close"])
                won = payload["won"]
            except (ValueError, TypeError, KeyError):
                continue
            if type(contract_id) is not int or contract_id in vistos:
                continue
            if not math.isfinite(profit) or epoch <= 0 or type(won) is not bool:
                continue
            if not symbol or not direcao:
                continue
            vistos.add(contract_id)
            operacoes.append(
                {
                    "id": "ledger:%d" % contract_id,
                    "symbol": symbol,
                    "direction": direcao,
                    "profit": profit,
                    "epoch": epoch,
                    "hora": self._extrai_hora(epoch),
                    "resultado": "win" if won else "loss",
                    "origem": ORIGEM_LEDGER,
                    "agentes": list(agentes.get(signal_id, [])),
                }
            )
        # Ignoradas = toda linha 'result' que nao virou operacao (sem
        # ordem, payload invalido, duplicata, profit/epoch invalidos).
        return operacoes, total - len(operacoes), vistos

    def _ler_intents(self, conn: sqlite3.Connection, ja_vistos: set) -> tuple:
        """Operacoes order_intents settled nao contadas pelo journal.

        Retorna (operacoes, ignoradas). Linha settled sem contrato,
        lucro/epoch invalidos ou sem decisao/sinal e ignorada
        (fail-closed, contada); duplicata do journal nao e ignorada,
        ja foi contada na fonte journal.
        """
        try:
            total = conn.execute(
                "SELECT COUNT(*) FROM order_intents WHERE state = 'settled'"
            ).fetchone()[0]
            rows = conn.execute(
                "SELECT oi.contract_id, oi.settle_profit, oi.settle_epoch,"
                " s.id, s.symbol, d.direction"
                " FROM order_intents oi"
                " JOIN decisions d ON d.id = oi.decision_id"
                " JOIN signals s ON s.id = d.signal_id"
                " WHERE oi.state = 'settled'"
                " ORDER BY oi.created_ms, oi.contract_id"
            ).fetchall()
        except sqlite3.Error:
            return [], 0
        agentes = self._mapa_agentes(conn)
        operacoes = []
        duplicadas = 0
        vistos = set(ja_vistos)
        for contract_id, profit_txt, epoch, signal_id, symbol, direcao in rows:
            if type(contract_id) is int and contract_id in ja_vistos:
                duplicadas += 1
                continue
            try:
                profit = float(profit_txt)
                epoch_i = int(epoch)
            except (TypeError, ValueError):
                continue
            if type(contract_id) is not int or contract_id in vistos:
                continue
            if not math.isfinite(profit) or epoch_i <= 0:
                continue
            if not symbol or not direcao:
                continue
            vistos.add(contract_id)
            operacoes.append(
                {
                    "id": "ledger:%d" % contract_id,
                    "symbol": symbol,
                    "direction": direcao,
                    "profit": profit,
                    "epoch": epoch_i,
                    "hora": self._extrai_hora(epoch_i),
                    "resultado": "win" if profit > 0 else "loss",
                    "origem": ORIGEM_LEDGER,
                    "agentes": list(agentes.get(signal_id, [])),
                }
            )
        return operacoes, total - len(operacoes) - duplicadas

    def _ler_paper(self, conn: sqlite3.Connection) -> tuple:
        """Operacoes paper resolvidas (sem atribuicao por agente).

        Retorna (operacoes, ignoradas). Tabela ausente => ([], 0).
        """
        operacoes = []
        ignoradas = 0
        try:
            rows = conn.execute(
                "SELECT position_id, symbol, direction, payout, outcome,"
                " exit_ts FROM paper_positions WHERE status = 'resolved'"
                " AND outcome IN ('win', 'loss') AND exit_ts IS NOT NULL"
                " ORDER BY exit_ts, position_id"
            ).fetchall()
        except sqlite3.Error:
            return [], 0
        for pid, symbol, direcao, payout, outcome, epoch in rows:
            try:
                payout_f = float(payout)
                epoch_i = int(epoch)
            except (ValueError, TypeError):
                ignoradas += 1
                continue
            if not math.isfinite(payout_f) or payout_f <= 1.0 or epoch_i <= 0:
                ignoradas += 1
                continue
            if not symbol or not direcao:
                ignoradas += 1
                continue
            profit = (payout_f - 1.0) if outcome == "win" else -1.0
            operacoes.append(
                {
                    "id": "paper:%s" % pid,
                    "symbol": symbol,
                    "direction": direcao,
                    "profit": profit,
                    "epoch": epoch_i,
                    "hora": self._extrai_hora(epoch_i),
                    "resultado": "win" if outcome == "win" else "loss",
                    "origem": ORIGEM_PAPER,
                    "agentes": [],
                }
            )
        return operacoes, ignoradas

    def ler_operacoes(self, conn: sqlite3.Connection) -> tuple:
        """Todas as operacoes liquidadas + total de linhas ignoradas."""
        ops_ledger, ign_ledger, vistos = self._ler_ledger(conn)
        ops_intents, ign_intents = self._ler_intents(conn, vistos)
        ops_paper, ign_paper = self._ler_paper(conn)
        return (ops_ledger + ops_intents + ops_paper,
                ign_ledger + ign_intents + ign_paper)


def _balde() -> dict:
    return {"n": 0, "wins": 0, "losses": 0, "profit_total": 0.0}


def _finaliza(balde: dict) -> dict:
    n = balde["n"]
    balde["win_rate"] = (balde["wins"] / n) if n else 0.0
    balde["ev"] = (balde["profit_total"] / n) if n else 0.0
    return balde


def cortes(operacoes: list, ignoradas: int = 0) -> dict:
    """Computa os 4 cortes + resumo a partir das operacoes lidas."""
    por_par: dict = {}
    por_hora: dict = {}
    por_direcao: dict = {}
    por_agente: dict = {}
    resumo = {
        "operacoes": 0,
        "wins": 0,
        "losses": 0,
        "profit_total": 0.0,
        "origens": {ORIGEM_LEDGER: 0, ORIGEM_PAPER: 0},
        "ignoradas": ignoradas,
        "sem_agente": 0,
    }

    def _soma(tabela: dict, chave: str, op: dict) -> None:
        balde = tabela.setdefault(chave, _balde())
        balde["n"] += 1
        if op["resultado"] == "win":
            balde["wins"] += 1
        else:
            balde["losses"] += 1
        balde["profit_total"] += op["profit"]

    for op in operacoes:
        resumo["operacoes"] += 1
        resumo["origens"][op["origem"]] += 1
        if op["resultado"] == "win":
            resumo["wins"] += 1
        else:
            resumo["losses"] += 1
        resumo["profit_total"] += op["profit"]
        if not op["agentes"]:
            resumo["sem_agente"] += 1
        _soma(por_par, op["symbol"], op)
        _soma(por_hora, "%02d" % op["hora"], op)
        _soma(por_direcao, op["direction"], op)
        for agente in op["agentes"]:
            _soma(por_agente, agente, op)

    total = resumo["operacoes"]
    resumo["win_rate"] = (resumo["wins"] / total) if total else 0.0
    resumo["ev"] = (resumo["profit_total"] / total) if total else 0.0
    return {
        "schema_version": SCHEMA_VERSION,
        "resumo": resumo,
        "por_par": {k: _finaliza(v) for k, v in sorted(por_par.items())},
        "por_hora": {k: _finaliza(v) for k, v in sorted(por_hora.items())},
        "por_direcao": {k: _finaliza(v) for k, v in sorted(por_direcao.items())},
        "por_agente": {k: _finaliza(v) for k, v in sorted(por_agente.items())},
        "notas": [
            "origem 'real' = order_intents settled e/ou journal kind='result'"
            " (caminho de ordem/ledger, dedupe por contrato);"
            " 'paper' = paper_positions resolvidas.",
            "soma dos baldes por agente != total de operacoes: um sinal pode"
            " ter varios aprovadores e o paper nao tem atribuicao por agente.",
            "hora = hora UTC do settle/exit; win = profit > 0.",
        ],
    }


def gerar_relatorio(db_path: str) -> dict:
    """Le o banco (so leitura) e retorna o relatorio com os 4 cortes."""
    medicao = Medicao(db_path)
    with medicao._ro() as conn:
        operacoes, ignoradas = medicao.ler_operacoes(conn)
    return cortes(operacoes, ignoradas)


def relatorio_markdown(rel: dict) -> str:
    """Versao legivel do relatorio (deterministica, sem relogio)."""

    def _tabela(titulo: str, tabela: dict) -> list:
        linhas = [f"## {titulo}", "", "| corte | n | wins | losses | win_rate | profit_total | ev |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for chave, b in tabela.items():
            linhas.append(
                "| %s | %d | %d | %d | %.2f | %.2f | %.2f |"
                % (chave, b["n"], b["wins"], b["losses"],
                   b["win_rate"], b["profit_total"], b["ev"])
            )
        linhas.append("")
        return linhas

    r = rel["resumo"]
    out = ["# Medicao por par, hora, direcao e agente (item 2)", "",
           "## Resumo", "",
           "| operacoes | wins | losses | win_rate | profit_total | ev |",
           "|---:|---:|---:|---:|---:|---:|",
           "| %d | %d | %d | %.2f | %.2f | %.2f |" % (
               r["operacoes"], r["wins"], r["losses"],
               r["win_rate"], r["profit_total"], r["ev"]),
           "",
           "origens: real=%d paper=%d; ignoradas=%d; sem_agente=%d" % (
               r["origens"][ORIGEM_LEDGER], r["origens"][ORIGEM_PAPER],
               r["ignoradas"], r["sem_agente"]),
           ""]
    out += _tabela("Por par", rel["por_par"])
    out += _tabela("Por hora (UTC)", rel["por_hora"])
    out += _tabela("Por direcao", rel["por_direcao"])
    out += _tabela("Por agente", rel["por_agente"])
    out += ["## Notas", ""]
    out += ["- " + nota for nota in rel["notas"]]
    out.append("")
    return "\n".join(out)


def main(argv=None) -> int:
    """CLI: python3 analysis/medicao.py --db <banco> --saida <dir>.

    Escreve relatorio.json + relatorio.md em --saida. Saida 0 = ok,
    1 = erro de banco, 2 = argumentos invalidos.
    """
    parser = argparse.ArgumentParser(
        description="Relatorio offline por par, hora, direcao e agente (item 2)."
    )
    parser.add_argument("--db", required=True, help="caminho do banco SQLite (so leitura)")
    parser.add_argument(
        "--saida", default="./medicao-relatorio",
        help="diretorio de saida (criado se faltar)",
    )
    args = parser.parse_args(argv)
    try:
        rel = gerar_relatorio(args.db)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print("medicao: erro: %s" % exc, file=sys.stderr)
        return 1
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / "relatorio.json").write_text(
        json.dumps(rel, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (saida / "relatorio.md").write_text(
        relatorio_markdown(rel), encoding="utf-8"
    )
    r = rel["resumo"]
    print(
        "medicao: %d operacoes (%d wins, win_rate %.2f, ev %.2f) em %s"
        % (r["operacoes"], r["wins"], r["win_rate"], r["ev"], saida)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
