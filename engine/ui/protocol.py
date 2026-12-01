"""Protocolo UI<->motor (baseado na proposta CONTRATO-DADOS.md v1 da Frente G; campos ainda a confirmar com a G).

Somente leitura do banco + 4 comandos validados. SEM Deriv, SEM rede, SEM chaves.
Cada topico real sai com simulated=False; topico sem fonte real NAO e emitido
(a UI mantem o driver fake com selo SIMULADO). Dados ausentes = None, nunca zero.
"""
from __future__ import annotations
import json
import sqlite3
import time

HOST = "127.0.0.1"
DEFAULT_PORT = 8787
PATH = "/omni"
MAX_MSG_BYTES = 4096
CONFIG_WRITABLE = {"alerta_queda_whatsapp": bool}
_DIRECTIONS = {"CALL", "PUT"}
# Emissao de conexoes/chaves/termos/backup: DEFAULT OFF ate a UI (G v3.15) homologar contra este formato.
CONFIG_EXTENDED_ENABLED = False
BACKUP_DESTINO = "drive_privado"      # pasta local sincronizada do Drive privado (sem rede aqui)
BACKUP_RETENCAO_DIAS = 30
SECRET_WORDS = ("key", "token", "secret", "senha", "password", "chave_valor")


def envelope(topic: str, data, *, now_ms: int | None = None, simulated: bool = False) -> dict:
    return {"topic": topic, "ts": int(now_ms if now_ms is not None else time.time() * 1000),
            "simulated": bool(simulated), "data": data}


def _has_secret_key(obj) -> bool:
    if isinstance(obj, dict):
        return any(any(w in str(k).lower() for w in SECRET_WORDS) or _has_secret_key(v)
                   for k, v in obj.items())
    if isinstance(obj, list):
        return any(_has_secret_key(v) for v in obj)
    return False


def _table(conn, name) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def topic_trades_history(conn, limit: int = 20):
    if not (_table(conn, "orders") and _table(conn, "decisions") and _table(conn, "signals")):
        return None
    from engine.ops.cut_epoch import read_cut_signal_id
    cut = read_cut_signal_id(conn)
    rows = conn.execute(
        "SELECT o.id, s.symbol, d.direction, o.buy_price, o.status, o.duration_s FROM orders o"
        " JOIN decisions d ON d.id=o.decision_id JOIN signals s ON s.id=d.signal_id"
        " WHERE s.id>? ORDER BY o.id DESC LIMIT ?", (cut, int(limit))).fetchall()
    items = []
    for oid, sym, direction, price, status, dur in rows:
        result = {"won": "win", "lost": "loss", "open": "aberto"}.get(status)
        d = str(direction).upper()
        items.append({"id": f"t-{oid}", "ativo": sym, "direcao": "CALL" if d in ("CALL", "RISE") else "PUT" if d in ("PUT", "FALL") else None,
                      "valor": round(float(price), 2), "resultado": result,
                      "pnl": None,  # lucro vem da PROVA do broker, nunca do link: indisponivel aqui
                      "duracao_s": int(dur)})
    return {"items": items}


def topic_config(conn):
    out = {"alerta_queda_whatsapp": None}
    if _table(conn, "engine_state"):
        row = conn.execute("SELECT value FROM engine_state WHERE key='ui.alerta_queda_whatsapp'").fetchone()
        if row is not None:
            out["alerta_queda_whatsapp"] = row[0] == "1"
    # status de chaves: indisponivel (so booleano, sem valores). conexoes/chaves/termos: chaves de topo reservadas
    # (None = desconhecido; subchaves dependem da G). backup: POLITICA DECLARADA deste motor (destino e retencao),
    # NAO configuracao verificada nem "backup funcionando" (o outdir e livre e o Drive nao e provado).
    base = {"chaves_configuradas": None, **out}
    if CONFIG_EXTENDED_ENABLED is not True:
        return base            # conjunto legado: a UI atual rejeita chave desconhecida
    # FORMATO ESTENDIDO (gated): subchaves exatas pedidas pela G; bool so medido, null = desconhecido (nunca default).
    return {**base, "conexoes": {"google": None, "deriv": None},
            "chaves": {"agentes": None, "zep": None},
            "termos": {"cboe": None},
            "backup": {"destino": BACKUP_DESTINO, "retencao_dias": BACKUP_RETENCAO_DIAS}}


def topic_account(conn):
    # motor_ligado: indisponivel ate o runner publicar heartbeat real (timestamp+epoch+TTL).
    # A flag 'running' do banco e INTENCAO/stop solicitado, nao estado observado.
    stop = None
    if _table(conn, "engine_state"):
        row = conn.execute("SELECT value FROM engine_state WHERE key='running'").fetchone()
        # estrito: so '0'/'1' (str); qualquer outro valor persistido = desconhecido (None)
        stop = None if row is None or not isinstance(row[0], str) or row[0] not in ("0", "1") else row[0] == "0"
    # modo: indisponivel ate haver conta autenticada provada; nunca afirmar DEMO por constante
    return {"modo": None, "motor_ligado": None, "stop_solicitado": stop, "saldo": None, "perda_dia": None}


def topic_cacador_observacoes(conn, limit: int = 10):
    """Varredura shadow-only dos 25 pares reais: ultimas observacoes do cacador.
    Somente leitura; sem fonte real (sem journal) o topico NAO e emitido."""
    if not _table(conn, "journal"):
        return None
    from engine.reporting import fetch_recent_hunter_observations
    return {"items": fetch_recent_hunter_observations(conn, limit)}

def topic_cortes_recentes(conn, limit: int = 10):
    """Log visivel do motivo de cada veto: ultimos cortes do funil (dl_cut).
    Somente leitura; sem fonte real (sem journal) o topico NAO e emitido."""
    if not _table(conn, "journal"):
        return None
    from engine.reporting import fetch_recent_cuts
    return {"items": fetch_recent_cuts(conn, limit)}


# sources.status: FEATURE GATE DEFAULT OFF (SOURCES_TOPIC_ENABLED). O topico nao esta na whitelist do contrato atual da G:
# ativar so apos negociar contrato (tokens de estado, subchaves). Os estados abaixo sao PROPOSTA interna, nao contrato.
SOURCES_TOPIC_ENABLED = False

# cortes.recentes: FEATURE GATE DEFAULT OFF (CUTS_TOPIC_ENABLED). Mesmo padrao do
# sources.status: o topico nao esta na whitelist do contrato atual do painel;
# ligar exige atualizacao do contrato do cliente (bridge/panel_snapshot).
CUTS_TOPIC_ENABLED = False
# cacador.observacoes: FEATURE GATE DEFAULT OFF (HUNTER_TOPIC_ENABLED). Mesmo padrao
# do sources.status/cortes.recentes: ligar exige whitelist no contrato do painel.
HUNTER_TOPIC_ENABLED = False
# (nome, tabela, coluna de ESCOPO (ativo), coluna de COLETA, coluna do DADO, tolerancia_s por fonte).
_SOURCES = (("Deriv", "ticks", "symbol", "received_ms", "epoch", 300),
            ("RSS", "news_sentiment_items", "source", "fetched_at", None, 7200))   # dcol None: fetched_at mede coleta, nao conteudo


def _latest_ms(conn, table, col, now_ms):
    """(status, ts_ms): status in ok | sem_dados (tabela/coluna ausente ou zero linhas validas) | erro_sqlite.
    ts = maior timestamp VALIDO (<= agora) entre as 50 linhas mais recentes (limita a consulta; nao prova cobertura)."""
    from engine.collector_health import _valid_epoch
    try:
        rows = conn.execute(f"SELECT {col} FROM {table} ORDER BY {col} DESC LIMIT 50").fetchall()
    except sqlite3.OperationalError as exc:
        m = str(exc).lower()
        return ("sem_dados", None) if ("no such table" in m or "no such column" in m) else ("erro_sqlite", None)
    except sqlite3.Error:
        return ("erro_sqlite", None)
    best = None
    for (v,) in rows:
        e = _valid_epoch(v)
        if e is not None and e * 1000 <= now_ms and (best is None or e > best):
            best = e
    return ("ok", int(best * 1000)) if best is not None else ("sem_dados", None)


def _latest_pair(conn, table, scol, ccol, dcol, now_ms, expected):
    """(status, coleta_ms, dado_ms, cobertura). latest POR ativo ANTES de qualquer limite global: para cada ativo
    esperado (config) consulta so as suas linhas (ORDER BY coleta, dado, rowid DESC; ate 50), usa a de coleta valida
    mais recente e, em empate de coleta, o maior dado valido. Agregado conservador: coleta = a mais antiga, dado = o mais
    antigo, e dado None se algum ativo coletado nao tem dado valido. cobertura=True SO se `expected` foi dado e TODOS
    os ativos esperados tem coleta valida; sem `expected`, os ativos vem de DISTINCT (ate 200) so para reportar e
    cobertura e False (amostra nao e saude total)."""
    from engine.collector_health import _valid_epoch
    try:
        if expected:
            scopes = sorted(str(x) for x in expected)
        else:
            scopes = sorted(str(r[0]) for r in conn.execute(f"SELECT DISTINCT {scol} FROM {table} LIMIT 200").fetchall())
        per = {}
        dc = f", {dcol}" if dcol else ""
        for sc in scopes:
            rows = conn.execute(f"SELECT {ccol}{dc} FROM {table} WHERE {scol} = ? ORDER BY {ccol} DESC, "
                                f"{(dcol + ' DESC, ') if dcol else ''}rowid DESC LIMIT 50", (sc,)).fetchall()
            best = None
            for r in rows:
                c = _valid_epoch(r[0])
                if c is None or c * 1000 > now_ms:
                    continue
                d = _valid_epoch(r[1]) if dcol else None
                d = d if d is not None and d * 1000 <= now_ms else None
                cand = (c, -1.0 if d is None else d)
                if best is None or cand > best:
                    best = cand
            if best is not None:
                per[sc] = best
    except sqlite3.OperationalError as exc:
        m = str(exc).lower()
        return ("sem_dados", None, None, False) if ("no such table" in m or "no such column" in m) else ("erro_sqlite", None, None, False)
    except sqlite3.Error:
        return ("erro_sqlite", None, None, False)
    if not per:
        return ("sem_dados", None, None, False)
    cov = bool(expected) and all(str(x) in per for x in expected)
    coleta = min(v[0] for v in per.values())
    dados = [v[1] for v in per.values()]
    dado = None if (not dcol or any(x < 0 for x in dados)) else min(dados)
    return ("ok", int(coleta * 1000), int(dado * 1000) if dado is not None else None, cov)


def topic_sources(conn, *, now_ms=None, live=frozenset(), falhas=frozenset(), expected=None):
    """CONTRATO de 5 campos por fonte (gated OFF): {nome, estado, ultima_coleta_at, dado_idade_s, coleta_status}.
    ativo EXIGE: prova de coleta externa (`live`) + coleta fresca + dado valido com 0 <= idade <= tolerancia, tudo da
    MESMA linha. atrasado: dado alem da tolerancia DA FONTE, ou prova + coleta velha. caido: SOMENTE `falhas`
    (evidencia positiva). Fonte sem timestamp de conteudo (RSS): dado_idade_s None, nunca ativo. Demais: desconhecido.
    `expected` = {fonte: ativos esperados da config}; sem ele ou com ativo faltando, nunca ativo (cobertura desconhecida).
    coleta_status: verificada (em `live` com coleta valida) | nao_verificada | sem_dados | indisponivel."""
    t = int(now_ms if now_ms is not None else time.time() * 1000)
    fontes = []
    for nome, table, scol, ccol, dcol, limit_s in _SOURCES:
        st, coleta, dado, cov = _latest_pair(conn, table, scol, ccol, dcol, t, (expected or {}).get(nome))
        idade = (t - dado) // 1000 if dado is not None else None
        prova = nome in live
        cs = "verificada" if (prova and coleta is not None) else "nao_verificada"   # verificada exige coleta valida
        if st == "erro_sqlite":
            estado, cs = "desconhecido", "indisponivel"
        elif nome in falhas:
            estado = "caido"
            cs = cs if coleta is not None else "sem_dados"                       # caido nao e prova de coleta
        elif coleta is None:
            estado, cs = "desconhecido", "sem_dados"
        elif idade is not None and idade > limit_s:
            estado = "atrasado"
        elif prova and (t - coleta) > limit_s * 1000:
            estado = "atrasado"
        elif cov and prova and idade is not None and 0 <= idade <= limit_s:
            estado = "ativo"     # exige cobertura de TODOS os ativos esperados da config
        else:
            estado = "desconhecido"      # sem prova, sem dado valido ou sem timestamp de conteudo
        fontes.append({"nome": nome, "estado": estado, "ultima_coleta_at": coleta, "dado_idade_s": idade, "coleta_status": cs})
    return {"fontes": fontes}


TOPICS = {"account": topic_account, "trades.history": topic_trades_history, "config": topic_config}


def snapshot(conn, *, now_ms=None, motor=None, live=frozenset(), sources_enabled=None, cuts_enabled=None, hunter_enabled=None, expected_assets=None) -> dict:
    """motor: (motor_ligado, observed_at_ms) do Lifecycle. bool SO com observed_at inteiro (nao bool) > 0 e nao
    futuro; em qualquer outro caso ambos None."""
    t = int(now_ms if now_ms is not None else time.time() * 1000)
    mv, mo = motor if isinstance(motor, tuple) and len(motor) == 2 else (None, None)
    if not (type(mv) is bool and type(mo) is int and 0 < mo <= t):
        mv, mo = None, None
    data = {}
    absent = []
    if sources_enabled is None:
        sources_enabled = SOURCES_TOPIC_ENABLED
    if cuts_enabled is None:
        cuts_enabled = CUTS_TOPIC_ENABLED
    if hunter_enabled is None:
        hunter_enabled = HUNTER_TOPIC_ENABLED
    topics = dict(TOPICS)
    if sources_enabled is True:
        topics["sources.status"] = topic_sources
    if cuts_enabled is True:
        topics["cortes.recentes"] = topic_cortes_recentes
    if hunter_enabled is True:
        topics["cacador.observacoes"] = topic_cacador_observacoes
    for name, fn in topics.items():
        try:
            value = topic_sources(conn, now_ms=t, live=live, expected=expected_assets) if name == "sources.status" else fn(conn)
        except sqlite3.Error:
            value = None
        if name == "account" and value is not None:
            value = dict(value, motor_ligado=mv)
        if value is not None:
            data[name] = value
        else:
            absent.append(name)
    # 'absent' obriga o cliente a LIMPAR estado real anterior desses topicos
    # (snapshot completo, nao parcial). sampled_at = hora da leitura; observed_at
    # so existe quando a fonte tem timestamp proprio (hoje nenhuma): None, nunca inventado.
    meta = {n: {"sampled_at": t, "observed_at": None, "source_status": "db_local"} for n in data}
    if "sources.status" in meta:
        meta["sources.status"]["source_status"] = "db_local_derivado"   # observed_at None: nao ha observacao propria
    if "account" in meta:
        meta["account"]["observed_at"] = mo
    env = envelope("state.snapshot", data, now_ms=now_ms)
    env["absent"] = absent
    env["meta"] = meta
    return env


def _result(cmd, ok, erro=None, now_ms=None, estado=None):
    # ok nunca significa sucesso operacional: o motor ainda nao le estas intencoes.
    return envelope("command.result", {"cmd": cmd, "ok": ok, "erro": erro, "estado": estado,
                                       "recebido": estado is not None}, now_ms=now_ms)


def _write_isolated(db_path, sql, params):
    """Transacao propria (conexao nova, BEGIN IMMEDIATE): nunca commita pendencia alheia."""
    c = sqlite3.connect(db_path, timeout=5, isolation_level=None)
    try:
        c.execute("BEGIN IMMEDIATE")
        c.execute(sql, params)
        c.execute("COMMIT")
    except BaseException:
        try:
            c.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        c.close()


KNOWN_CMDS = ("parar_tudo", "operar", "config.set", "config.testar_conexao")


def peek_cmd(raw):
    """Extrai so o nome do comando (str curta) para rotular recusas; nunca executa, nunca ecoa valores."""
    try:
        if isinstance(raw, str):
            raw = raw.encode("utf-8", "replace")
        if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_MSG_BYTES:
            return None
        msg = json.loads(raw)
        if msg.get("topic") != "command":
            return None
        cmd = msg["data"]["cmd"]
        return cmd if isinstance(cmd, str) and cmd in KNOWN_CMDS else None  # allowlist: nunca ecoa texto livre
    except Exception:
        return None


def handle_message(db_path, raw, *, now_ms=None) -> dict:
    """Valida e executa UM comando. Nunca levanta; nunca toca Deriv/rede/segredos."""
    if isinstance(raw, str):
        raw = raw.encode("utf-8", "replace")
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_MSG_BYTES:
        return _result(None, False, "mensagem_invalida", now_ms)
    try:
        msg = json.loads(raw)
    except ValueError:
        return _result(None, False, "json_invalido", now_ms)
    if not isinstance(msg, dict) or msg.get("topic") != "command" or not isinstance(msg.get("data"), dict):
        return _result(None, False, "topico_invalido", now_ms)
    data = msg["data"]
    cmd = data.get("cmd")
    if cmd == "parar_tudo":
        try:
            _write_isolated(db_path, "INSERT OR REPLACE INTO engine_state(key,value) VALUES('running','0')", ())
        except sqlite3.Error:
            return _result(cmd, False, "falha_ao_registrar", now_ms)
        return _result(cmd, False, None, now_ms, "pendente_nao_integrado")
    if cmd == "operar":
        # contrato valida o shape, mas o executor NAO esta liberado (ordem do main)
        valid = (isinstance(data.get("direcao"), str) and data.get("direcao") in _DIRECTIONS and isinstance(data.get("ativo"), str)
                 and type(data.get("expiracao_s")) is int and data["expiracao_s"] > 0
                 and isinstance(data.get("valor"), (int, float)) and not isinstance(data.get("valor"), bool)
                 and data["valor"] > 0)
        return _result(cmd, False, "parametros_invalidos" if not valid else "execucao_nao_liberada", now_ms)
    if cmd == "config.set":
        path, value = data.get("path"), data.get("valor")
        typ = CONFIG_WRITABLE.get(path) if isinstance(path, str) else None
        if typ is None or type(value) is not typ:
            return _result(cmd, False, "config_nao_permitida", now_ms)
        try:
            _write_isolated(db_path, "INSERT OR REPLACE INTO engine_state(key,value) VALUES(?,?)",
                            (f"ui.{path}", "1" if value else "0"))
        except sqlite3.Error:
            return _result(cmd, False, "falha_ao_registrar", now_ms)
        return _result(cmd, False, None, now_ms, "pendente_nao_integrado")
    if cmd == "config.testar_conexao":
        return _result(cmd, False, "teste_de_rede_nao_liberado", now_ms)  # sem Deriv/rede ate liberacao
    if cmd in ("salvar_chave", "config.salvar_chave", "set_mode"):
        # segredo/modo nunca entram por UI/WS: recusa explicita, sem ler nem ecoar valores
        return _result(cmd, False, "nao_suportado", now_ms)
    return _result(cmd if isinstance(cmd, str) and len(cmd) < 40 else None, False, "comando_desconhecido", now_ms)
