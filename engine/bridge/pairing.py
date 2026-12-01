"""Pareamento presencial da ponte PC-nuvem (frente F) - lado PC, PURO.

DESENHO-PAREAMENTO-PRESENCIAL-v3.md + recortes v4/v5 (registro: v4
resolve os bloqueios 1-6 de 17:45:47; v5 resolve os bloqueios 1-5 de
18:03 - erro nunca ecoa nome/valor de entrada, init em transacao
unica com user_version so persistida no commit, schema efetivo
validado na abertura, revogar recusa linha violada ANTES de mutar,
surrogate isolado = PairingError; v6 resolve os bloqueios A/B de
18:21 - schema efetivo EXATO canonico, indices so de constraint e
nunca parciais, RecursionError de profundidade = PairingError fixa).
CONTRATO DESTA FASE: armazenamento/reserva/revogacao/validacao OFFLINE
- NAO pareamento funcional. Wiring FECHADO para TODOS os estados.

Fixado pelo v3:
- NENHUMA chave real e gerada/exibida/provisionada neste recorte
  (generate_device_key EXIGE seam de teste; emissao real = desenho
  de provisionamento separado);
- sqlite guarda SOMENTE fingerprint + metadados; reuso do MESMO device
  PROIBIDO (tombstone terminal; PC novo = device novo);
- criacao do banco SOMENTE por criar_db_pareamento (O_EXCL, caminho
  canonico derivado do database_path autoritativo); abertura normal
  NUNCA cria; ausente/corrompido = RECUSA;
- digest interno = hex SHA-256 completo (64 chars, sem hifens);
  formato exibido = 8 grupos de 8 com hifens (so tela);
- verificar_habilitacao SEMPRE recusa nesta fase; conferir_vinculo e
  relatorio, NUNCA pronto/pareado;
- nenhuma decisao de seguranca depende de relogio.

Recorte v4 (sobre o v3):
- B1: CLI revogar NUNCA fabrica a confirmacao: le do operador via
  stdin (EOF/ausente/divergente = RECUSA rc 1, nada persistido);
- B2: validacao por fullmatch (newline final nunca escapa) com
  comprimentos exatos em owner/device/ceremony_id/key_hex;
- B3: envelope key_bytes com tipo ESTRITO (type(x) is int; 32.0,
  True, "32" = RECUSA);
- B4: ceremony_id UNIQUE persistente no schema; duplicata = falha
  tipada SEM tocar na reserva original;
- B5: URI sqlite SEMPRE percent-codificada (_uri_rw); '#', '?', '%',
  espaco, Unicode e separador Windows nao quebram a reabertura;
- B6: integridade na ABERTURA (varredura completa: estados
  reconhecidos, RESERVA sem fingerprint, REVOGADO consistente,
  formatos exatos, PRAGMA user_version) E na LEITURA (por linha);
  linha violada = RECUSA, nunca corresponde=True. E verificacao de
  INTEGRIDADE, nao autenticacao;
- conexao fechada em TODA excecao (abertura e criacao); rollback
  normalizado SEM perder a causa (raise ... from);
- CLI: argparse rejeita opcao desconhecida/valor ausente (rc 2);
  NENHUMA opcao de caminho existe; caminho deriva do contexto.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import quote

PAIRING_VERSION = "omnidayt.bridge.pairing.v2"
PAIRING_DB_NAME = "bridge_pairing.db"
ALG_FIXO = "HMAC-SHA256"
KEY_BYTES_FIXO = 32
MAX_ENVELOPE_BYTES = 4096
_PROFUNDIDADE_MAX_JSON = 32
DB_USER_VERSION = 1
_NOME_RE = re.compile(r"[a-z0-9._-]{1,64}")
_HEX64_RE = re.compile(r"[0-9a-f]{64}")
_CREATED_MAX = 2 ** 53
_ESTADOS = ("RESERVA", "PENDENTE", "REVOGADO")


class PairingError(RuntimeError):
    """Recusa de pareamento (fail-closed)."""


def fixed_pairing_db_path(database_path) -> Path:
    """Caminho CANONICO do banco de pareamento, derivado do
    database_path AUTORITATIVO do chamador (regra F6)."""
    return Path(database_path).expanduser().with_name(PAIRING_DB_NAME)


def _uri_rw(canon) -> str:
    """URI sqlite mode=rw com o caminho SEMPRE percent-codificado
    (B5): '#', '?', '%', espaco, Unicode e separador Windows ('\\')
    nao quebram a reabertura. mode=rw preservado: NUNCA cria."""
    return "file:%s?mode=rw" % quote(str(canon))


def _validar_key(key) -> bytes:
    if not isinstance(key, bytes) or len(key) != KEY_BYTES_FIXO:
        raise PairingError("chave precisa ser bytes com exatamente "
                           "%d bytes" % KEY_BYTES_FIXO)
    return key


def _validar_nome(campo, valor) -> str:
    # fullmatch (B2): newline final ou sobra NUNCA escapa
    if not isinstance(valor, str) or not _NOME_RE.fullmatch(valor):
        raise PairingError("%s fora do alfabeto/tamanho permitido"
                           % campo)
    return valor


def _validar_hex64(campo, valor) -> str:
    if not isinstance(valor, str) or not _HEX64_RE.fullmatch(valor):
        raise PairingError("%s invalido" % campo)
    return valor


def _validar_created(now_ms) -> int:
    if type(now_ms) is not int or not 0 <= now_ms <= _CREATED_MAX:
        raise PairingError("created_ms invalido")
    return now_ms


def generate_device_key(_urandom=None) -> bytes:
    """SEAM DE TESTE OBRIGATORIA (v4): chamar SEM fonte declarada =
    RECUSA - gerar chave real NAO e autorizado nesta fase (a emissao
    real depende do desenho de provisionamento, recorte separado).
    A fonte recebe o numero de bytes e DEVE devolver exatamente
    KEY_BYTES_FIXO bytes."""
    if _urandom is None:
        raise PairingError(
            "geracao de chave real NAO autorizada nesta fase "
            "(seam de teste obrigatoria)")
    key = _urandom(KEY_BYTES_FIXO)
    if not isinstance(key, bytes) or len(key) != KEY_BYTES_FIXO:
        raise PairingError("fonte de entropia devolveu material "
                           "invalido")
    return key


def _digest(key) -> str:
    """Digest INTERNO: hex SHA-256 completo, 64 chars, sem hifens."""
    return hashlib.sha256(_validar_key(key)).hexdigest()


def formatar_fingerprint(key) -> str:
    """Formato EXIBIDO (so tela/leitura humana): o mesmo digest em 8
    grupos de 8 com hifens. Confirma IGUALDADE do segredo - NAO
    identidade nem autoridade."""
    d = _digest(key)
    return "-".join(d[i:i + 8] for i in range(0, 64, 8))


def make_envelope(owner, device, key, ceremony_id, created_ms) -> str:
    """Envelope canonico (schema estrito). NAO gera chave: recebe o
    material do chamador. Contem key_hex: NUNCA persistir, logar ou
    transmitir este texto. JSON canonico NAO e autenticacao."""
    owner = _validar_nome("owner", owner)
    device = _validar_nome("device", device)
    key = _validar_key(key)
    _validar_hex64("ceremony_id", ceremony_id)
    created_ms = _validar_created(created_ms)
    obj = {"v": PAIRING_VERSION, "owner": owner, "device": device,
           "key_hex": key.hex(), "created_ms": created_ms,
           "fingerprint": _digest(key), "alg": ALG_FIXO,
           "key_bytes": KEY_BYTES_FIXO, "ceremony_id": ceremony_id}
    return json.dumps(obj, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))


def _sem_duplicatas(pares):
    obj = {}
    for k, v in pares:
        if k in obj:
            # NUNCA ecoar o nome/valor da entrada (v5-B1): o nome da
            # chave pode conter o proprio material
            raise PairingError("chave JSON duplicada")
        obj[k] = v
    return obj


def validar_envelope(texto) -> dict:
    """Schema ESTRITO do envelope: tamanho maximo ANTES do parse,
    chaves duplicadas rejeitadas, campos exatos, tipos estritos
    (B3: key_bytes so aceita type(x) is int), algoritmo/tamanho
    fixos, fingerprint recomputado. Mensagens de erro NUNCA ecoam
    material. JSON canonico NAO e autenticacao."""
    if not isinstance(texto, str):
        raise PairingError("envelope nao textual")
    try:
        tamanho = len(texto.encode("utf-8"))
    except UnicodeError:
        # surrogate isolado etc. (v5-B5): recusa tipada, nunca escapa
        raise PairingError("envelope nao e texto UTF-8 valido")
    if tamanho > MAX_ENVELOPE_BYTES:
        raise PairingError("envelope acima de %d bytes"
                           % MAX_ENVELOPE_BYTES)
    # limite EXPLICITO de profundidade (v6-B/P3; scanner corrigido na
    # v7 - ressalva 1 do OK offline da v6), deterministico e
    # independente do limite de recursao do ambiente: aninhamento
    # ESTRUTURAL acima do teto = recusa fixa, ANTES do parse, sem ecoar
    # payload. O scanner RECONHECE strings e escapes: dentro de string,
    # '"' so fecha fora de escape e '\\' consome o caractere seguinte,
    # entao brackets em strings NAO alteram a contagem. (O contador
    # ingenuo da v6 era alterado por ']'/'[' dentro de strings e podia
    # SUBestimar a profundidade - corrigido, nao apenas documentado.)
    profundidade = 0
    em_string = False
    escape = False
    for ch in texto:
        if em_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                em_string = False
            continue
        if ch == '"':
            em_string = True
        elif ch in "[{":
            profundidade += 1
            if profundidade > _PROFUNDIDADE_MAX_JSON:
                raise PairingError("estrutura JSON profunda demais")
        elif ch in "]}":
            profundidade -= 1
    try:
        obj = json.loads(texto, object_pairs_hook=_sem_duplicatas)
    except PairingError:
        raise
    except RecursionError:
        # retaguarda do limite explicito: mensagem fixa, nunca escapa
        raise PairingError("estrutura JSON profunda demais")
    except ValueError:
        raise PairingError("envelope nao e JSON")
    if type(obj) is not dict:
        raise PairingError("envelope nao e objeto")
    esperados = {"v", "owner", "device", "key_hex", "created_ms",
                 "fingerprint", "alg", "key_bytes", "ceremony_id"}
    if set(obj) != esperados:
        raise PairingError("campos do envelope divergentes")
    if obj["v"] != PAIRING_VERSION:
        raise PairingError("versao do envelope divergente")
    _validar_nome("owner", obj["owner"])
    _validar_nome("device", obj["device"])
    kh = obj["key_hex"]
    _validar_hex64("key_hex", kh)
    _validar_created(obj["created_ms"])
    if obj["alg"] != ALG_FIXO:
        raise PairingError("algoritmo divergente")
    if type(obj["key_bytes"]) is not int or \
            obj["key_bytes"] != KEY_BYTES_FIXO:
        raise PairingError("tamanho de chave divergente")
    _validar_hex64("ceremony_id", obj["ceremony_id"])
    _validar_hex64("fingerprint", obj["fingerprint"])
    if obj["fingerprint"] != _digest(bytes.fromhex(kh)):
        raise PairingError("fingerprint nao confere com a chave")
    return obj


def _schema(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS pairing ("
        " device TEXT PRIMARY KEY, owner TEXT NOT NULL,"
        " fingerprint TEXT, state TEXT NOT NULL,"
        " ceremony_id TEXT NOT NULL UNIQUE,"
        " created_ms INTEGER NOT NULL, revoked_ms INTEGER)")
    conn.execute("PRAGMA user_version = %d" % DB_USER_VERSION)


def criar_db_pareamento(database_path, _fabrica_conn=None) -> Path:
    """Criacao EXPLICITA offline do banco, SOMENTE no caminho canonico,
    O_EXCL real: existente = RECUSA, NUNCA sobrescreve/apaga. Init em
    TRANSACAO UNICA: erro em QUALQUER ponto (DDL, PRAGMA, commit)
    fecha a conexao e deixa artefato SEM user_version, que a
    REABERTURA recusa, sem apagar nem substituir.
    _fabrica_conn: SEAM DE TESTE declarada; producao NUNCA passa."""
    canon = fixed_pairing_db_path(database_path).resolve()
    fabrica = _fabrica_conn or sqlite3.connect
    try:
        fd = os.open(str(canon), os.O_CREAT | os.O_EXCL | os.O_RDWR)
        os.close(fd)
    except FileExistsError:
        raise PairingError("db do pareamento ja existe: %s "
                           "(nunca sobrescrever)" % canon)
    except OSError as e:
        raise PairingError("falha ao criar db: %s" % type(e).__name__)
    conn = None
    try:
        # init em TRANSACAO UNICA (v5-B2): DDL/PRAGMA so persistem
        # com o commit; falha em QUALQUER ponto = rollback = artefato
        # SEM user_version, que a reabertura recusa
        conn = fabrica(str(canon), isolation_level=None)
        conn.execute("BEGIN IMMEDIATE")
        _schema(conn)
        conn.commit()
        conn.close()
    except sqlite3.Error as e:
        # artefato invalido PERMANECE (nunca apagar); a reabertura
        # recusa por integridade; conexao SEMPRE fechada
        if conn is not None:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            conn.close()
        raise PairingError("falha na init do db: %s"
                           % type(e).__name__) from e
    return canon


def _validar_linha(row) -> None:
    """Invariantes de INTEGRIDADE de uma linha (B6) - NAO e
    autenticacao. Qualquer violacao = PairingError."""
    device, owner, fingerprint, state, ceremony_id, created_ms, \
        revoked_ms = row
    try:
        _validar_nome("device", device)
        _validar_nome("owner", owner)
        _validar_hex64("ceremony_id", ceremony_id)
        _validar_created(created_ms)
    except PairingError as e:
        raise PairingError("integridade violada (device %r): %s"
                           % (device if isinstance(device, str)
                              else "?", e)) from e
    if state not in _ESTADOS:
        raise PairingError("integridade violada (device %s): estado "
                           "nao reconhecido" % device)
    if fingerprint is not None:
        _validar_hex64("fingerprint", fingerprint)
    if state == "RESERVA":
        # RESERVA e SEM segredo: fingerprint OBRIGATORIAMENTE NULL
        if fingerprint is not None or revoked_ms is not None:
            raise PairingError("integridade violada (device %s): "
                               "RESERVA inconsistente" % device)
    elif state == "PENDENTE":
        if fingerprint is None or revoked_ms is not None:
            raise PairingError("integridade violada (device %s): "
                               "PENDENTE inconsistente" % device)
    else:  # REVOGADO
        if revoked_ms is None:
            raise PairingError("integridade violada (device %s): "
                               "REVOGADO sem revoked_ms" % device)
        _validar_created(revoked_ms)


_COLUNAS = ("device", "owner", "fingerprint", "state",
            "ceremony_id", "created_ms", "revoked_ms")


def _schema_sql_esperado() -> str:
    """SQL canonico da tabela, produzido pelo PROPRIO _schema num banco
    em memoria (comparacao exata do schema efetivo, v6-A)."""
    conn = sqlite3.connect(":memory:")
    try:
        _schema(conn)
        return conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table'"
            " AND name='pairing'").fetchone()[0]
    finally:
        conn.close()


def _validar_schema(conn) -> None:
    """Schema EFETIVO EXATO validado na abertura (v5-B3, v6-A): o
    CREATE TABLE gravado tem que ser byte a byte o canonico (cobre
    colunas/ordem/tipos/NOT NULL/PK/UNIQUE integral); NENHUM indice
    criado por usuario (todo indice tem que vir de constraint,
    sql IS NULL) e NENHUM indice PARCIAL (partial=0 - um UNIQUE
    parcial, ex.: WHERE state='PENDENTE', NAO protege RESERVA);
    NENHUM trigger/view. Nao basta user_version nem linhas validas."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table'"
        " AND name='pairing'").fetchone()
    if row is None or row[0] != _schema_sql_esperado():
        raise PairingError("schema divergente (nao canonico)")
    for idx in conn.execute("PRAGMA index_list(pairing)"):
        # idx: seq, name, unique, origin, partial
        if idx[4]:
            raise PairingError("indice parcial proibido")
        nome = str(idx[1]).replace('"', '""')
        sql_idx = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index'"
            " AND name=\"%s\"" % nome).fetchone()
        if sql_idx is not None and sql_idx[0] is not None:
            raise PairingError("indice criado por usuario proibido")
    if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type IN ('trigger',"
            " 'view') LIMIT 1").fetchone() is not None:
        raise PairingError("trigger/view proibidos no banco")


class PairingStore:
    """Estado duravel do pareamento no PC. Abertura NORMAL: deriva o
    caminho canonico do database_path autoritativo; NUNCA cria
    (URI mode=rw percent-codificada); ausente/corrompido/integridade
    violada = RECUSA, com a conexao SEMPRE fechada. Transicoes em
    TRANSACAO UNICA (BEGIN IMMEDIATE); erro sqlite = RECUSA, nunca
    permite; rollback normalizado SEM perder a causa.

    _fabrica_conn: SEAM DE TESTE declarada (injecao de falha de
    commit/rollback); producao NUNCA passa."""

    def __init__(self, database_path, _fabrica_conn=None):
        canon = fixed_pairing_db_path(database_path).resolve()
        fabrica = _fabrica_conn or sqlite3.connect
        self.conn = None
        try:
            # mode=rw: abre SOMENTE se existir - NUNCA cria, nem na
            # corrida (ausente = OperationalError = RECUSA)
            self.conn = fabrica(_uri_rw(canon), uri=True,
                                check_same_thread=False)
            versao = self.conn.execute(
                "PRAGMA user_version").fetchone()[0]
            if versao != DB_USER_VERSION:
                raise PairingError("versao do banco divergente: %s"
                                   % versao)
            _validar_schema(self.conn)  # schema EFETIVO (v5-B3)
            # integridade na ABERTURA: varredura completa (B6)
            for linha in self.conn.execute(
                    "SELECT device, owner, fingerprint, state,"
                    " ceremony_id, created_ms, revoked_ms"
                    " FROM pairing"):
                _validar_linha(tuple(linha))
        except PairingError:
            if self.conn is not None:
                self.conn.close()
                self.conn = None
            raise
        except sqlite3.Error as e:
            if self.conn is not None:
                self.conn.close()
                self.conn = None
            raise PairingError("db do pareamento ausente/ilegivel/"
                               "corrompido: %s"
                               % type(e).__name__) from e

    def _executar(self, fn):
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            out = fn()
            self.conn.commit()
            return out
        except PairingError:
            self._rollback_seguro()
            raise
        except sqlite3.Error as e:
            self._rollback_seguro(e)
            raise PairingError("falha sqlite: %s"
                               % type(e).__name__) from e

    def _rollback_seguro(self, causa=None):
        """Rollback SEM perder a causa (v4): se o proprio rollback
        falha, a mensagem carrega OS DOIS tipos e __cause__ segue
        sendo o erro original."""
        try:
            self.conn.rollback()
        except sqlite3.Error as rb:
            raise PairingError(
                "falha sqlite: %s (rollback tambem falhou: %s)"
                % (type(causa).__name__ if causa else "?",
                   type(rb).__name__)) from (causa or rb)

    def iniciar(self, owner, device, created_ms, _ceremony=None) -> dict:
        """Abre RESERVA de cerimonia (SEM segredo, SEM fingerprint).
        Device existente em QUALQUER estado = RECUSA (reuso proibido;
        recomecar apos revogar exige device NOVO). ceremony_id UNIQUE
        persistente (B4): duplicata = falha tipada, reserva original
        INTOCAVEL. Concorrencia: exatamente UMA cerimonia vence."""
        owner = _validar_nome("owner", owner)
        device = _validar_nome("device", device)
        created_ms = _validar_created(created_ms)
        cid = _ceremony or os.urandom(32).hex()
        _validar_hex64("ceremony_id", cid)

        def _tx():
            row = self.conn.execute(
                "SELECT state FROM pairing WHERE device = ?",
                (device,)).fetchone()
            if row is not None:
                raise PairingError(
                    "device %r ja tem registro (%s): reuso PROIBIDO"
                    % (device, row[0]))
            try:
                self.conn.execute(
                    "INSERT INTO pairing (device, owner, fingerprint,"
                    " state, ceremony_id, created_ms, revoked_ms)"
                    " VALUES (?,?,NULL,'RESERVA',?,?,NULL)",
                    (device, owner, cid, created_ms))
            except sqlite3.IntegrityError as e:
                if "ceremony_id" in str(e):
                    raise PairingError(
                        "ceremony_id ja utilizada (unicidade "
                        "persistente)") from e
                raise
            return {"device": device, "owner": owner,
                    "state": "RESERVA", "ceremony_id": cid,
                    "created_ms": created_ms}
        return self._executar(_tx)

    def conferir(self, device):
        """Leitura PURA: sem efeito, sem promover estado, sem segredo
        (nao ha segredo no banco). Linha que viola invariante =
        RECUSA (B6), nunca devolvida como valida."""
        try:
            row = self.conn.execute(
                "SELECT owner, fingerprint, state, ceremony_id,"
                " created_ms, revoked_ms FROM pairing WHERE device"
                " = ?", (device,)).fetchone()
        except sqlite3.Error as e:
            raise PairingError("falha sqlite: %s"
                               % type(e).__name__) from e
        if row is None:
            return None
        _validar_linha((device,) + tuple(row))
        return {"device": device, "owner": row[0], "fingerprint": row[1],
                "state": row[2], "ceremony_id": row[3],
                "created_ms": row[4], "revoked_ms": row[5]}

    def revogar(self, device, confirmacao, revoked_ms) -> dict:
        """Tabela explicita (v3 ponto 3): existente nao revogado +
        confirmacao correta = REVOGADO persistido; ja revogado =
        idempotente; inexistente = {"state": "INEXISTENTE"} SEM
        registro; confirmacao errada/ausente = PairingError SEM
        alteracao. A confirmacao (digitada pelo operador na CLI,
        NUNCA fabricada) evita erro de operador; NAO autentica pessoa
        nem protege contra quem edita banco/.env. Promessa LIMITADA
        a novos starts."""
        device = _validar_nome("device", device)
        if not confirmacao or confirmacao != device:
            raise PairingError("confirmacao de revogacao "
                               "ausente/divergente")
        revoked_ms = _validar_created(revoked_ms)

        def _tx():
            row = self.conn.execute(
                "SELECT owner, fingerprint, state, ceremony_id,"
                " created_ms, revoked_ms FROM pairing WHERE device"
                " = ?", (device,)).fetchone()
            if row is None:
                return {"device": device, "state": "INEXISTENTE"}
            # linha violada = RECUSA ANTES de qualquer mutacao
            # (v5-B4): INVALID nunca e convertido silenciosamente
            _validar_linha((device,) + tuple(row))
            if row[5] is not None:
                return self.conferir(device)
            self.conn.execute(
                "UPDATE pairing SET state = 'REVOGADO', revoked_ms"
                " = ? WHERE device = ?", (revoked_ms, device))
            return self.conferir(device)
        return self._executar(_tx)

    def conferir_vinculo(self, device, owner, ceremony_id, key) -> dict:
        """RELATORIO de correspondencia (diagnostico/teste): compara
        device/owner/ceremony_id/fingerprint AO REGISTRO. Linha com
        invariante violada = RECUSA (B6), NUNCA corresponde=True.
        O retorno NAO significa pronto, pareado nem habilitado."""
        device = _validar_nome("device", device)
        owner = _validar_nome("owner", owner)
        _validar_hex64("ceremony_id", ceremony_id)
        fp = _digest(key)
        rec = self.conferir(device)
        diverg = []
        if rec is None:
            diverg.append("device")
        else:
            if rec["owner"] != owner:
                diverg.append("owner")
            if rec["ceremony_id"] != ceremony_id:
                diverg.append("ceremony_id")
            if rec["fingerprint"] != fp:
                diverg.append("fingerprint")
        return {"corresponde": not diverg, "divergencias": diverg,
                "state": (rec["state"] if rec else "INEXISTENTE")}

    def verificar_habilitacao(self, device, owner, ceremony_id,
                              key) -> None:
        """SEMPRE RECUSA nesta fase (v3 ponto 2): NENHUM estado
        (RESERVA, PENDENTE ou REVOGADO) habilita o gate, INCLUSIVE com
        todos os valores correspondentes. Wiring FECHADO."""
        raise PairingError(
            "habilitacao do gate FECHADA nesta fase (contrato de "
            "armazenamento/reserva/revogacao/validacao, nao de "
            "pareamento funcional)")

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None


def _main(argv, _stdin=None, _agora=None) -> int:
    """CLI offline (python -m engine.bridge.pairing). NAO autoriza
    executar no PC. SEM subcomando de emissao/ativacao e SEM opcao de
    caminho: o caminho deriva do contexto do chamador (config do
    motor). Parser rejeita opcao desconhecida/valor ausente (rc 2).
    A confirmacao de revogacao e SEMPRE digitada pelo operador
    (B1) - NUNCA fabricada pelo programa.
    _stdin/_agora: SEAMS DE TESTE declaradas; producao NUNCA passa."""
    import argparse
    import sys
    import time
    parser = argparse.ArgumentParser(
        prog="python -m engine.bridge.pairing",
        description="CLI offline do pareamento (armazenamento/"
                    "reserva/revogacao/validacao)")
    parser.add_argument("comando", choices=("criar-db", "iniciar",
                                            "conferir", "revogar"))
    parser.add_argument("--device")
    parser.add_argument("--owner")
    try:
        args = parser.parse_args(argv[1:])
    except SystemExit as e:
        # erro de parse = rc 2; --help = rc 0 (calibragem 18:04)
        return e.code if isinstance(e.code, int) else 2
    # caminho derivado do CONTEXTO do chamador (config do motor);
    # NENHUMA opcao de caminho existe na CLI
    from engine.config import Settings
    database_path = Settings().database_path
    stdin = _stdin if _stdin is not None else sys.stdin
    agora = _agora if _agora is not None \
        else (lambda: int(time.time() * 1000))
    try:
        if args.comando == "criar-db":
            print("[pareamento] db criado: %s"
                  % criar_db_pareamento(database_path))
            return 0
        if not args.device:
            sys.stderr.write("--device e obrigatorio\n")
            return 2
        store = PairingStore(database_path)
        try:
            if args.comando == "iniciar":
                if not args.owner:
                    sys.stderr.write("--owner e obrigatorio no "
                                     "iniciar\n")
                    return 2
                rec = store.iniciar(args.owner, args.device, agora())
                print("[pareamento] RESERVA aberta: device=%s "
                      "ceremony_id=%s (SEM segredo nesta fase)"
                      % (rec["device"], rec["ceremony_id"]))
                return 0
            if args.comando == "conferir":
                rec = store.conferir(args.device)
                if rec is None:
                    print("[pareamento] device %r NAO pareado"
                          % args.device)
                    return 1
                print("[pareamento] device=%s owner=%s estado=%s"
                      % (rec["device"], rec["owner"], rec["state"]))
                return 0
            # revogar (B1): confirmacao SEMPRE do operador
            sys.stderr.write("[pareamento] para revogar, digite o "
                             "nome do device: ")
            sys.stderr.flush()
            linha = stdin.readline()
            if linha == "":
                sys.stderr.write("[pareamento] RECUSADO: confirmacao "
                                 "ausente (EOF)\n")
                return 1
            rec = store.revogar(args.device, linha.rstrip("\r\n"),
                                agora())
            print("[pareamento] device=%s estado=%s"
                  % (rec["device"], rec["state"]))
            return 0
        finally:
            store.close()
    except PairingError as e:
        sys.stderr.write("[pareamento] RECUSADO: %s\n" % e)
        return 1


if __name__ == "__main__":
    import sys
    sys.exit(_main(sys.argv))
