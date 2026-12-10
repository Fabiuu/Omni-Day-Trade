"""Migracao do historico 1.0.0 para 1.1.0 (trades/ledger) - uso unico.

Roda no PC, durante/apos o update do instalador 1.0.0 -> 1.1.0, com o
motor PARADO, sobre o `data/omni.db` preservado byte a byte pelo update
(item 34) e o `work/launcher-continuo.jsonl`. Nao toca no motor, nao
muda schema vivo, nao copia pesos nem conclusoes.

O que faz, nesta ordem (fail-closed; qualquer falha aborta sem tocar
o banco, e o backup ja existe):
  1. Backup INTEGRO primeiro: copia `omni.db` (+ `-wal`/`-shm` se
     existirem) para `data/backups/historia-1-0-0-<UTC>/` e verifica
     byte a byte por sha256 (origem vs copia). Divergiu = aborta.
  2. Le os trades liquidados 1.0.0 (mesma leitura PROVADA de
     `analysis/medicao.py`: journal kind='result' + paper_positions
     resolvidas). Ignorados (sem ordem/sinal, payload invalido,
     duplicata) sao contados, nao importados.
  3. Importa cada trade marcado `origem='1.0.0'` (com `fonte` 'real' ou
     'paper' preservada) na tabela NOVA `historico_1_0_0`.
  4. EXCLUI do aprendizado (incluido=0, peso=0.0, motivo registrado):
     (a) settle_epoch >= 2026-12-09 01:30 BRT (04:30 UTC,
     CORTE_09_12_0130_EPOCH); (b) settle dentro de um periodo de
     parada (HALT): intervalos [halt_ts, proximo
     runner_commit_episodio) extraidos do launcher-continuo.jsonl
     (eventos 'halt' tem ts; 'stop' sem ts NAO e capturado — ver
     ressalva) + intervalos extras de --parada. Precedencia: corte
     antes de parada. Intervalo e [inicio, fim): settle exatamente
     no inicio da parada e excluido; exatamente no fim (resume),
     incluido.
  5. NAO copia pesos/conclusoes: nao escreve em agent_scores,
     stats_regime_hour nem medidor_acertos. O novo sistema recalcula;
     o trade legado incluido entra com PESO_LEGADO (0.5, metade do
     neutro 1.0), registrado por linha e no registro da migracao.
  6. Grava o registro da migracao na tabela NOVA
     `migracao_historia_1_1_0` (uma linha por execucao) e o relatorio
     JSON (stdout + arquivo). Tudo (import + registro) numa unica
     transacao BEGIN IMMEDIATE ... COMMIT; falhou = ROLLBACK.

Idempotente: ja migrado (registro 'concluida') recusa (exit 2) salvo
--forcar (refaz backup e reimporta). Trava do banco (motor rodando)
aborta antes de escrever (exit 3). Se o banco mudar entre o backup e
o lock (re-hash diverge), aborta (exit 3).

Ressalvas (PROVADO na investigacao):
- Eventos 'stop' do jsonl (sentinela STOP/STOP_DONO) NAO tem ts, por
  isso paradas manuais nao sao capturadas sozinhas; declare-as com
  --parada INICIO:FIM (epoch segundos, repetivel). Eventos 'halt'
  (HALT automatico) tem ts e sao capturados.
- O consumo pelo aprendizado (scorecard/regime lerem
  historico_1_0_0 com peso legado) e FOLLOW-UP de motor, fora deste
  script: o contrato esta documentado no PR (tabela, peso, consultas).
  Este script so prepara os dados; sem ele o aprendizado 1.1.0 nao
  ve o legado (cut_epoch o poe em quarentena, peso 0).
- PRAGMA user_version NAO e tocado (dominio do runner de migracao
  de schema, engine/storage/migracoes.py).

Uso:
    python analysis/migracao_historia_1_0_0.py --install-dir <dir>
        [--saida <relatorio.json>] [--parada INICIO:FIM]... [--forcar]
    python analysis/migracao_historia_1_0_0.py --db <omni.db>
        --work-root <work/> [...]

Exit: 0 ok; 1 erro; 2 args invalidos ou ja migrado; 3 precondicao
(banco ausente/symlink/travado, backup divergiu, banco mudou).
So stdlib + analysis.medicao. So DEMO. Sem rede, sem segredo.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analysis import medicao  # noqa: E402

# 2026-12-09 01:30 BRT = 04:30 UTC (BRT = UTC-3).
CORTE_09_12_0130_EPOCH = 1796790600
CORTE_09_12_0130_BR = "2026-12-09T01:30:00-03:00"
# Peso do trade legado no recalculo (neutro = 1.0; piso do scorecard = 0.5).
PESO_LEGADO = 0.5
ORIGEM_LEGADO = "1.0.0"
TABELA_HISTORICO = "historico_1_0_0"
TABELA_REGISTRO = "migracao_historia_1_1_0"
MOTIVO_CORTE = "corte_09_12_0130"
MOTIVO_PARADA = "periodo_parada"

DDL_HISTORICO = """CREATE TABLE IF NOT EXISTS historico_1_0_0 (
    id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    direction TEXT NOT NULL,
    profit REAL NOT NULL,
    settle_epoch INTEGER NOT NULL,
    origem TEXT NOT NULL DEFAULT '1.0.0',
    fonte TEXT NOT NULL,
    incluido INTEGER NOT NULL CHECK (incluido IN (0, 1)),
    motivo_exclusao TEXT,
    peso REAL NOT NULL,
    migrated_at_ms INTEGER NOT NULL
)"""
IDX_HISTORICO = (
    "CREATE INDEX IF NOT EXISTS idx_historico_1_0_0_incluido_epoch"
    " ON historico_1_0_0 (incluido, settle_epoch)"
)
DDL_REGISTRO = """CREATE TABLE IF NOT EXISTS migracao_historia_1_1_0 (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    migrated_at_ms INTEGER NOT NULL,
    backup_dir TEXT NOT NULL,
    backup_sha256 TEXT NOT NULL,
    corte_epoch INTEGER NOT NULL,
    peso_legado REAL NOT NULL,
    total_lidas INTEGER NOT NULL,
    importadas INTEGER NOT NULL,
    excluidas_corte INTEGER NOT NULL,
    excluidas_parada INTEGER NOT NULL,
    ignoradas INTEGER NOT NULL,
    paradas_n INTEGER NOT NULL,
    jsonl_ausente INTEGER NOT NULL,
    status TEXT NOT NULL
)"""

# Eventos do launcher-continuo.jsonl com ts (epoch segundos).
EVENTO_HALT = "halt"
EVENTO_RESUME = "runner_commit_episodio"


class MigracaoErro(RuntimeError):
    """Falha esperada da migracao. Mensagem ASCII, sem dado sensivel."""


class JaMigrada(MigracaoErro):
    """Banco ja migrado (registro 'concluida'); exige --forcar."""


def sha256_arquivo(path: Path) -> str:
    """sha256 hex de um arquivo (leitura em blocos)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            bloco = f.read(1024 * 1024)
            if not bloco:
                break
            h.update(bloco)
    return h.hexdigest()


def _sem_link(path: Path, rotulo: str) -> Path:
    """Rejeita symlink no caminho (mesma regra do medidor/medicao)."""
    p = Path(path)
    for parte in (p, *p.parents):
        if parte.is_symlink():
            raise MigracaoErro("%s_symlink" % rotulo)
    return p


def backup_banco(db_path: Path) -> tuple:
    """Copia db (+wal/+shm) para data/backups/historia-1-0-0-<UTC>/ e
    verifica byte a byte por sha256. Devolve (backup_dir, {rel: sha256}).
    Nao abre o banco (nenhum checkpoint/recovery antes da copia)."""
    db = Path(db_path)
    pasta = db.parent / "backups"
    pasta.mkdir(parents=True, exist_ok=True)
    carimbo = time.strftime("%Y%m%d-%H%M%S", time.gmtime(time.time()))
    destino = pasta / ("historia-1-0-0-" + carimbo)
    n = 1
    while destino.exists():
        n += 1
        destino = pasta / ("historia-1-0-0-%s-%d" % (carimbo, n))
    destino.mkdir(parents=True)
    hashes = {}
    for sufixo in ("", "-wal", "-shm"):
        origem = Path(str(db) + sufixo)
        if not origem.is_file():
            continue
        copia = destino / (db.name + sufixo)
        shutil.copyfile(origem, copia)
        h_origem = sha256_arquivo(origem)
        h_copia = sha256_arquivo(copia)
        if h_origem != h_copia:
            raise MigracaoErro("backup_divergiu:%s" % sufixo)
        hashes[db.name + sufixo] = h_origem
    if db.name not in hashes:
        raise MigracaoErro("backup_sem_db")
    return destino, hashes


def ler_periodos_parada(jsonl_path, paradas_extras=()):
    """Deriva periodos de parada do launcher-continuo.jsonl.

    'halt' (com ts) abre um periodo; o proximo
    'runner_commit_episodio' (com ts) depois dele fecha. Sem resume,
    o periodo e aberto (fim None = ate o infinito). Intervalos
    sobrepostos sao fundidos. Eventos sem ts valido sao ignorados
    (contados). 'stop' sem ts nao abre periodo (ressalva no modulo).

    Devolve (periodos, info) com periodos = [(inicio, fim|None)] em
    ordem, e info com halts_encontrados, stops_sem_ts, eventos_sem_ts,
    jsonl_ausente.
    """
    info = {"halts_encontrados": 0, "stops_sem_ts": 0,
            "eventos_sem_ts": 0, "jsonl_ausente": False}
    periodos = []
    caminho = Path(jsonl_path) if jsonl_path is not None else None
    eventos = []  # (ts, tipo) com ts valido, em ordem de arquivo
    if caminho is None or not caminho.is_file():
        info["jsonl_ausente"] = True
    else:
        try:
            linhas = caminho.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise MigracaoErro("jsonl_ilegivel:%s" % exc.__class__.__name__)
        for linha in linhas.splitlines():
            linha = linha.strip()
            if not linha:
                continue
            try:
                obj = json.loads(linha)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            evento = obj.get("evento")
            if evento == "stop" and "ts" not in obj:
                info["stops_sem_ts"] += 1
            ts = obj.get("ts")
            if type(ts) is bool or not isinstance(ts, (int, float)):
                info["eventos_sem_ts"] += 1
                continue
            ts = float(ts)
            if ts <= 0:
                info["eventos_sem_ts"] += 1
                continue
            if evento == EVENTO_HALT:
                info["halts_encontrados"] += 1
                eventos.append((ts, "halt"))
            elif evento == EVENTO_RESUME:
                eventos.append((ts, "resume"))
    # Constroi intervalos: cada halt fecha no proximo resume depois dele.
    resumes = sorted(ts for ts, tipo in eventos if tipo == "resume")
    for ts, tipo in eventos:
        if tipo != "halt":
            continue
        fim = None
        for r in resumes:
            if r > ts:
                fim = r
                break
        periodos.append((ts, fim))
    periodos.extend((float(i), float(f) if f is not None else None)
                    for i, f in paradas_extras)
    return _fundir(periodos), info


def _fundir(periodos):
    """Funde intervalos sobrepostos/contiguos, ordenados. fim None =
    aberto (estende ao infinito)."""
    fundidos = []
    for inicio, fim in sorted(periodos):
        ultimo_fim = fundidos[-1][1] if fundidos else None
        if fundidos and inicio <= (ultimo_fim if ultimo_fim is not None
                                   else float("inf")):
            a_inicio, a_fim = fundidos[-1]
            if fim is None or a_fim is None:
                fundidos[-1] = (a_inicio, None)
            else:
                fundidos[-1] = (a_inicio, max(a_fim, fim))
        else:
            fundidos.append((inicio, fim))
    return fundidos


def em_parada(epoch: int, periodos) -> bool:
    """True se epoch cai em [inicio, fim) de algum periodo (fim None =
    aberto: epoch >= inicio)."""
    for inicio, fim in periodos:
        if epoch >= inicio and (fim is None or epoch < fim):
            return True
    return False


def classificar(op: dict, periodos) -> tuple:
    """(incluido, motivo_exclusao, peso) de uma operacao lida.

    Precedencia: corte 09/12 01:30 antes de periodo de parada.
    """
    epoch = op["epoch"]
    if epoch >= CORTE_09_12_0130_EPOCH:
        return (0, MOTIVO_CORTE, 0.0)
    if em_parada(epoch, periodos):
        return (0, MOTIVO_PARADA, 0.0)
    return (1, None, PESO_LEGADO)


def _ja_migrada(conn: sqlite3.Connection) -> bool:
    try:
        row = conn.execute(
            "SELECT 1 FROM migracao_historia_1_1_0"
            " WHERE status = 'concluida' LIMIT 1").fetchone()
    except sqlite3.Error:
        return False
    return row is not None


def migrar(db_path, work_root, *, paradas_extras=(), forcar=False,
           saida=None, busy_timeout_ms=5000) -> dict:
    """Executa a migracao. Devolve o relatorio (dict). Levanta
    MigracaoErro/JaMigrada em falha (banco intacto: rollback).
    busy_timeout_ms so existe para teste (lock rapido); producao usa 5s."""
    db = _sem_link(db_path, "db")
    raiz = _sem_link(work_root, "work_root")
    if not db.is_file():
        raise MigracaoErro("db_ausente")
    if not raiz.is_dir():
        raise MigracaoErro("work_root_ausente")
    agora_ms = int(time.time() * 1000)

    # 0) Ja migrado? (so leitura; nao escreve nada aqui.)
    conn_ro = sqlite3.connect("file:" + str(db) + "?mode=ro", uri=True,
                              timeout=busy_timeout_ms / 1000.0)
    try:
        ja = _ja_migrada(conn_ro)
    except sqlite3.OperationalError as exc:
        raise MigracaoErro("banco_travado:%s" % exc.__class__.__name__)
    finally:
        conn_ro.close()
    if ja and not forcar:
        raise JaMigrada("ja_migrada")
    # 1) Backup INTEGRO primeiro (sem abrir o banco).
    backup_dir, hashes = backup_banco(db)
    # 2) Lock de escrita (motor tem de estar parado).
    conn = sqlite3.connect(str(db), timeout=busy_timeout_ms / 1000.0)
    try:
        conn.execute("PRAGMA busy_timeout = %d" % int(busy_timeout_ms))
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise MigracaoErro("banco_travado:%s" % exc.__class__.__name__)
        try:
            # 3) Re-hash: nada pode ter mudado entre backup e lock.
            for rel, esperado in hashes.items():
                if sha256_arquivo(db.parent / rel) != esperado:
                    raise MigracaoErro("banco_mudou_durante_backup")
            # 4) Ja migrado (rele DEPOIS do lock; quem perdeu a corrida
            # vira no-op/refusa aqui, nao depois de escrever).
            if _ja_migrada(conn) and not forcar:
                raise JaMigrada("ja_migrada")
            # 5) Le os trades (mesma leitura PROVADA da medicao).
            med = medicao.Medicao(str(db))
            operacoes, ignoradas = med.ler_operacoes(conn)
            # 6) Periodos de parada do jsonl (+ extras de --parada).
            jsonl = raiz / "launcher-continuo.jsonl"
            periodos, info_paradas = ler_periodos_parada(jsonl, paradas_extras)
            # 7) Importa (tudo numa transacao so).
            conn.execute(DDL_HISTORICO)
            conn.execute(IDX_HISTORICO)
            conn.execute(DDL_REGISTRO)
            if forcar:
                conn.execute("DELETE FROM historico_1_0_0")
                conn.execute("DELETE FROM migracao_historia_1_1_0")
            importadas = 0
            excluidas_corte = 0
            excluidas_parada = 0
            for op in operacoes:
                incluido, motivo, peso = classificar(op, periodos)
                if incluido:
                    importadas += 1
                elif motivo == MOTIVO_CORTE:
                    excluidas_corte += 1
                else:
                    excluidas_parada += 1
                conn.execute(
                    "INSERT INTO historico_1_0_0 (id, symbol, direction,"
                    " profit, settle_epoch, origem, fonte, incluido,"
                    " motivo_exclusao, peso, migrated_at_ms)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (op["id"], op["symbol"], op["direction"], op["profit"],
                     op["epoch"], ORIGEM_LEGADO, op["origem"], incluido,
                     motivo, peso, agora_ms))
            conn.execute(
                "INSERT INTO migracao_historia_1_1_0 (migrated_at_ms,"
                " backup_dir, backup_sha256, corte_epoch, peso_legado,"
                " total_lidas, importadas, excluidas_corte, excluidas_parada,"
                " ignoradas, paradas_n, jsonl_ausente, status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (agora_ms, str(backup_dir), hashes.get(db.name, ""),
                 CORTE_09_12_0130_EPOCH, PESO_LEGADO, len(operacoes),
                 importadas, excluidas_corte, excluidas_parada, ignoradas,
                 len(periodos), 1 if info_paradas["jsonl_ausente"] else 0,
                 "concluida"))
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    finally:
        conn.close()

    relatorio = {
        "schema_version": 1,
        "migrado_em_ms": agora_ms,
        "db": str(db),
        "backup_dir": str(backup_dir),
        "backup_sha256": hashes,
        "corte_epoch": CORTE_09_12_0130_EPOCH,
        "corte_brt": CORTE_09_12_0130_BR,
        "peso_legado": PESO_LEGADO,
        "total_lidas": len(operacoes),
        "importadas": importadas,
        "excluidas_corte": excluidas_corte,
        "excluidas_parada": excluidas_parada,
        "ignoradas": ignoradas,
        "paradas_n": len(periodos),
        "paradas": [[inicio, fim] for inicio, fim in periodos],
        "halts_encontrados": info_paradas["halts_encontrados"],
        "stops_sem_ts": info_paradas["stops_sem_ts"],
        "jsonl_ausente": info_paradas["jsonl_ausente"],
        "paradas_indeterminadas": bool(info_paradas["jsonl_ausente"]),
        "status": "concluida",
    }
    texto = json.dumps(relatorio, indent=2, sort_keys=True,
                       ensure_ascii=False) + "\n"
    if saida is None:
        saida = raiz / "migracao-historia-1-1-0.json"
    Path(saida).write_text(texto, encoding="utf-8")
    return relatorio


def _parada(texto: str) -> tuple:
    """Parse --parada INICIO:FIM (epoch segundos, INICIO < FIM)."""
    try:
        ini, fim = texto.split(":")
        ini_i, fim_i = int(ini), int(fim)
    except ValueError:
        raise argparse.ArgumentTypeError("parada_invalida")
    if ini_i < 0 or fim_i <= ini_i:
        raise argparse.ArgumentTypeError("parada_invalida")
    return (ini_i, fim_i)


def main(argv=None) -> int:
    """CLI. Exit: 0 ok; 1 erro; 2 args/ja migrado; 3 precondicao."""
    parser = argparse.ArgumentParser(
        description="Migracao do historico 1.0.0 para 1.1.0"
                    " (backup + import origem=1.0.0 + exclusoes).")
    parser.add_argument("--install-dir", default=None,
                        help="diretorio com work/ e data/omni.db")
    parser.add_argument("--db", default=None,
                        help="caminho do omni.db (com --work-root)")
    parser.add_argument("--work-root", default=None,
                        help="diretorio work/ (com --db)")
    parser.add_argument("--saida", default=None,
                        help="arquivo do relatorio JSON"
                             " (padrao: work/migracao-historia-1-1-0.json)")
    parser.add_argument("--parada", action="append", type=_parada,
                        default=[], metavar="INICIO:FIM",
                        help="periodo de parada extra (epoch s, repetivel)")
    parser.add_argument("--forcar", action="store_true",
                        help="refaz mesmo ja migrado")
    args = parser.parse_args(argv)
    if args.install_dir:
        inst = Path(args.install_dir)
        db_path = inst / "data" / "omni.db"
        work_root = inst / "work"
    elif args.db and args.work_root:
        db_path = Path(args.db)
        work_root = Path(args.work_root)
    else:
        parser.error("informe --install-dir ou --db + --work-root")
        return 2
    try:
        relatorio = migrar(db_path, work_root,
                           paradas_extras=tuple(args.parada),
                           forcar=args.forcar, saida=args.saida)
    except JaMigrada:
        print("migracao-historia: ja_migrada", file=sys.stderr)
        return 2
    except MigracaoErro as exc:
        print("migracao-historia: erro: %s" % exc, file=sys.stderr)
        return 1
    except (sqlite3.Error, OSError, ValueError) as exc:
        print("migracao-historia: erro: %s" % exc.__class__.__name__,
              file=sys.stderr)
        return 1
    print(json.dumps(relatorio, indent=2, sort_keys=True,
                     ensure_ascii=False))
    print("migracao-historia: %d lidas, %d importadas, %d excluidas_corte,"
          " %d excluidas_parada, %d ignoradas"
          % (relatorio["total_lidas"], relatorio["importadas"],
             relatorio["excluidas_corte"], relatorio["excluidas_parada"],
             relatorio["ignoradas"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
