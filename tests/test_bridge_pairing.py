"""Canarios do pareamento presencial (DESENHO-PAREAMENTO-PRESENCIAL-v3
+ recorte v4, bloqueios 1-6 de 17:45:47). Offline; raiz temporaria
declarada (tmp_path); PENDENTE so por SEAM DE TESTE (fixture SQL
direta). Canarios CAN-B1..CAN-B6 FALHAM contra o codigo anterior
(44bbbb7) - evidencia nos logs do pacote."""
import io
import json
import os
import sqlite3

import pytest

from engine.bridge import pairing
from engine.bridge.pairing import PairingError, PairingStore

KEY = bytes(range(32))
FP_HEX = ("630dcd2966c4336691125448bbb25b4ff412a49c732db2c8abc1b8581bd"
          "710dd")  # vetor fixo: SHA-256 de bytes(range(32))
CID = "ab" * 32
CID2 = "cd" * 32


@pytest.fixture()
def main_db(tmp_path):
    p = tmp_path / "main.db"
    p.write_bytes(b"")
    return str(p)


@pytest.fixture()
def db_ok(main_db):
    pairing.criar_db_pareamento(main_db)
    return main_db


def _seed_pendente(database_path, device="pc", owner="o-dono", key=KEY,
                   ceremony=CID, created=1000):
    """SEAM DE TESTE declarada: unica forma de criar PENDENTE nesta
    fase (nao existe na API do store nem na CLI)."""
    conn = sqlite3.connect(
        str(pairing.fixed_pairing_db_path(database_path)))
    conn.execute(
        "INSERT INTO pairing (device, owner, fingerprint, state,"
        " ceremony_id, created_ms, revoked_ms) VALUES (?,?,?,"
        "'PENDENTE',?,?,NULL)",
        (device, owner, pairing._digest(key), ceremony, created))
    conn.commit()
    conn.close()


def _settings_double(monkeypatch, database_path):
    import types
    monkeypatch.setattr(
        "engine.config.Settings",
        lambda: types.SimpleNamespace(database_path=database_path))


# ---------- canarios pre-existentes (14), mantidos/atualizados ----------

def test_fingerprint_vetor_fixo():
    import hashlib
    assert hashlib.sha256(KEY).hexdigest() == FP_HEX
    assert pairing._digest(KEY) == FP_HEX
    exib = pairing.formatar_fingerprint(KEY)
    assert exib == "-".join(FP_HEX[i:i + 8] for i in range(0, 64, 8))
    assert KEY.hex() not in exib
    with pytest.raises(PairingError):
        pairing._digest(b"\x01" * 31)


def test_envelope_vetor_e_estrito():
    e1 = pairing.make_envelope("o-dono", "pc", KEY, CID, 1000)
    assert e1 == pairing.make_envelope("o-dono", "pc", KEY, CID, 1000)
    esperado = ('{"alg":"HMAC-SHA256","ceremony_id":"%s","created_ms":'
                '1000,"device":"pc","fingerprint":"%s","key_bytes":32,'
                '"key_hex":"%s","owner":"o-dono",'
                '"v":"omnidayt.bridge.pairing.v2"}'
                % (CID, FP_HEX, KEY.hex()))
    assert e1 == esperado  # vetor de canonicalizacao byte a byte
    obj = pairing.validar_envelope(e1)
    assert obj["fingerprint"] == FP_HEX
    base = json.loads(e1)
    extra = dict(base, x=1)
    with pytest.raises(PairingError):
        pairing.validar_envelope(json.dumps(extra))
    menos = dict(base)
    del menos["alg"]
    with pytest.raises(PairingError):
        pairing.validar_envelope(json.dumps(menos))
    com_bool = dict(base, created_ms=True)
    with pytest.raises(PairingError):
        pairing.validar_envelope(json.dumps(com_bool))
    with pytest.raises(PairingError):
        pairing.validar_envelope(json.dumps(dict(base, v="v1")))
    with pytest.raises(PairingError):
        pairing.validar_envelope(
            json.dumps(dict(base, fingerprint="0" * 64)))
    with pytest.raises(PairingError):
        pairing.validar_envelope("nao-json")
    with pytest.raises(PairingError):
        pairing.validar_envelope("[1,2]")
    with pytest.raises(PairingError):
        pairing.validar_envelope(" " * 4097)


def test_envelope_chave_duplicada_recusada():
    e1 = pairing.make_envelope("o-dono", "pc", KEY, CID, 1000)
    dup = e1[:-1] + ',"owner":"o-dono"}'
    with pytest.raises(PairingError):
        pairing.validar_envelope(dup)


def test_criacao_explicita_sem_sobrescrever(main_db):
    canon = pairing.criar_db_pareamento(main_db)
    assert canon.exists()
    with pytest.raises(PairingError):
        pairing.criar_db_pareamento(main_db)


def test_abertura_nunca_cria(main_db):
    with pytest.raises(PairingError):
        PairingStore(main_db)
    assert not pairing.fixed_pairing_db_path(main_db).exists()


def test_db_corrompido_recusa(main_db):
    canon = pairing.fixed_pairing_db_path(main_db)
    canon.write_bytes(b"lixo nao sqlite")
    with pytest.raises(PairingError):
        PairingStore(main_db)


def test_reserva_sem_segredo_e_reuso_proibido(db_ok):
    store = PairingStore(db_ok)
    rec = store.iniciar("o-dono", "pc", 1000)
    assert rec["state"] == "RESERVA"
    assert store.conferir("pc")["fingerprint"] is None
    with pytest.raises(PairingError):
        store.iniciar("o-dono", "pc", 2000)
    store.revogar("pc", "pc", 3000)
    with pytest.raises(PairingError):
        store.iniciar("o-dono", "pc", 4000)
    store.close()
    import base64
    import glob
    b64 = base64.b64encode(KEY)
    for f in glob.glob(
            str(pairing.fixed_pairing_db_path(db_ok)) + "*"):
        dados = open(f, "rb").read()
        assert KEY not in dados
        assert KEY.hex().encode() not in dados
        assert b64 not in dados


def test_revogar_tabela_explicita(db_ok):
    store = PairingStore(db_ok)
    # inexistente: resultado explicito sem registro
    r = store.revogar("nada", "nada", 1000)
    assert r["state"] == "INEXISTENTE"
    assert store.conferir("nada") is None
    # confirmacao errada: nenhuma alteracao
    store.iniciar("o-dono", "pc", 1000)
    with pytest.raises(PairingError):
        store.revogar("pc", "errado", 1500)
    assert store.conferir("pc")["state"] == "RESERVA"
    # confirmacao AUSENTE (vazia/None): nenhuma alteracao
    for ausente in ("", None):
        with pytest.raises(PairingError):
            store.revogar("pc", ausente, 1600)
    assert store.conferir("pc")["state"] == "RESERVA"
    # existente nao revogado + confirmacao correta = REVOGADO
    rec = store.revogar("pc", "pc", 2000)
    assert rec["state"] == "REVOGADO" and rec["revoked_ms"] == 2000
    # ja revogado: idempotente, sem efeito
    rec2 = store.revogar("pc", "pc", 3000)
    assert rec2["revoked_ms"] == 2000
    store.close()
    # persiste apos REABRIR
    store2 = PairingStore(db_ok)
    assert store2.conferir("pc")["state"] == "REVOGADO"
    store2.close()


def test_revogar_pendente_vai_a_revogado(db_ok):
    _seed_pendente(db_ok)
    store = PairingStore(db_ok)
    rec = store.revogar("pc", "pc", 5000)
    assert rec["state"] == "REVOGADO"
    store.close()


def test_conferir_vinculo_relatorio(db_ok):
    _seed_pendente(db_ok)
    store = PairingStore(db_ok)
    ok = store.conferir_vinculo("pc", "o-dono", CID, KEY)
    assert ok["corresponde"] is True and ok["divergencias"] == []
    assert ok["state"] == "PENDENTE"
    # cada divergencia reportada por nome
    assert store.conferir_vinculo("pc", "outro", CID, KEY)[
        "divergencias"] == ["owner"]
    assert store.conferir_vinculo("pc", "o-dono", CID2, KEY)[
        "divergencias"] == ["ceremony_id"]
    assert store.conferir_vinculo("pc", "o-dono", CID,
                                  bytes(range(1, 33)))[
        "divergencias"] == ["fingerprint"]
    assert store.conferir_vinculo("nix", "o-dono", CID, KEY)[
        "divergencias"] == ["device"]
    # entrada malformada = PairingError
    with pytest.raises(PairingError):
        store.conferir_vinculo("pc", "o-dono", CID, None)
    # o relatorio NAO promove estado
    assert store.conferir("pc")["state"] == "PENDENTE"
    store.close()


def test_verificar_habilitacao_sempre_recusa(db_ok):
    _seed_pendente(db_ok)
    store = PairingStore(db_ok)
    for tentativa in (
            ("pc", "o-dono", CID, KEY),          # tudo correspondente
            ("pc", "o-dono", CID, bytes(32))):
        with pytest.raises(PairingError):
            store.verificar_habilitacao(*tentativa)
    store.iniciar("o-dono", "reserva1", 1000)
    with pytest.raises(PairingError):
        store.verificar_habilitacao("reserva1", "o-dono", CID, KEY)
    store.revogar("reserva1", "reserva1", 2000)
    with pytest.raises(PairingError):
        store.verificar_habilitacao("reserva1", "o-dono", CID, KEY)
    store.close()


def test_concorrencia_sequencial_reuso_proibido(db_ok):
    s1 = PairingStore(db_ok)
    s2 = PairingStore(db_ok)
    s1.iniciar("o-dono", "pc", 1000)
    with pytest.raises(PairingError):
        s2.iniciar("o-dono", "pc", 1001)
    s1.close()
    s2.close()


def test_init_falha_deixa_artefato_recusado(main_db, monkeypatch):
    # erro no meio da init: artefato invalido PERMANECE e a reabertura
    # RECUSA (integridade), sem apagar nem substituir
    real = pairing._schema

    def _falha(conn):
        raise sqlite3.Error("falha injetada")
    monkeypatch.setattr(pairing, "_schema", _falha)
    with pytest.raises(PairingError):
        pairing.criar_db_pareamento(main_db)
    canon = pairing.fixed_pairing_db_path(main_db)
    assert canon.exists()  # nada apagado
    monkeypatch.setattr(pairing, "_schema", real)
    with pytest.raises(PairingError):
        PairingStore(main_db)  # reabertura recusa artefato invalido


# ---------- CAN-B1: CLI revogar NUNCA fabrica confirmacao ----------

def test_b1_cli_revogar_sem_confirmacao_recusa(tmp_path, monkeypatch):
    """Repro exata do bloqueio 1: 'revogar --device pc1' SEM
    confirmacao (EOF) NAO pode retornar 0 nem persistir REVOGADO."""
    main_db = str(tmp_path / "main.db")
    _settings_double(monkeypatch, main_db)
    assert pairing._main(["prog", "criar-db"]) == 0
    assert pairing._main(["prog", "iniciar", "--device", "pc1",
                          "--owner", "o-dono"],
                         _agora=lambda: 1000) == 0
    # EOF (operador nao digitou nada)
    rc = pairing._main(["prog", "revogar", "--device", "pc1"],
                       _stdin=io.StringIO(""), _agora=lambda: 2000)
    assert rc == 1
    store = PairingStore(main_db)
    assert store.conferir("pc1")["state"] == "RESERVA"  # INTACTO
    store.close()


def test_b1_cli_revogar_confirmacao_errada_recusa(tmp_path,
                                                  monkeypatch):
    main_db = str(tmp_path / "main.db")
    _settings_double(monkeypatch, main_db)
    pairing._main(["prog", "criar-db"])
    pairing._main(["prog", "iniciar", "--device", "pc1", "--owner",
                   "o-dono"], _agora=lambda: 1000)
    rc = pairing._main(["prog", "revogar", "--device", "pc1"],
                       _stdin=io.StringIO("errado\n"),
                       _agora=lambda: 2000)
    assert rc == 1
    store = PairingStore(main_db)
    assert store.conferir("pc1")["state"] == "RESERVA"
    store.close()


def test_b1_cli_revogar_confirmacao_correta_persiste(tmp_path,
                                                     monkeypatch):
    main_db = str(tmp_path / "main.db")
    _settings_double(monkeypatch, main_db)
    pairing._main(["prog", "criar-db"])
    pairing._main(["prog", "iniciar", "--device", "pc1", "--owner",
                   "o-dono"], _agora=lambda: 1000)
    rc = pairing._main(["prog", "revogar", "--device", "pc1"],
                       _stdin=io.StringIO("pc1\n"),
                       _agora=lambda: 2000)
    assert rc == 0
    store = PairingStore(main_db)  # REABERTURA
    rec = store.conferir("pc1")
    assert rec["state"] == "REVOGADO" and rec["revoked_ms"] == 2000
    store.close()


# ---------- CAN-B2: fullmatch + comprimentos exatos ----------

def test_b2_newline_final_recusado_em_todos_os_campos(db_ok):
    store = PairingStore(db_ok)
    # owner/device com newline final (regex $ aceitava; fullmatch nao)
    with pytest.raises(PairingError):
        store.iniciar("o-dono\n", "pc", 1000)
    with pytest.raises(PairingError):
        store.iniciar("o-dono", "pc\n", 1000)
    with pytest.raises(PairingError):
        pairing.make_envelope("o-dono\n", "pc", KEY, CID, 1000)
    # ceremony_id/key_hex/fingerprint com newline final
    with pytest.raises(PairingError):
        store.iniciar("o-dono", "pc", 1000, _ceremony=CID + "\n")
    base = json.loads(pairing.make_envelope("o-dono", "pc", KEY, CID,
                                            1000))
    with pytest.raises(PairingError):
        pairing.validar_envelope(
            json.dumps(dict(base, key_hex=KEY.hex() + "\n")))
    with pytest.raises(PairingError):
        pairing.validar_envelope(
            json.dumps(dict(base, ceremony_id=CID + "\n")))
    # comprimentos exatos (nao e so tirar newline)
    with pytest.raises(PairingError):
        store.iniciar("a" * 65, "pc", 1000)
    with pytest.raises(PairingError):
        store.iniciar("", "pc", 1000)
    with pytest.raises(PairingError):
        store.iniciar("o-dono", "pc", 1000, _ceremony=CID[:-1])
    store.close()


# ---------- CAN-B3: key_bytes com tipo ESTRITO ----------

def test_b3_key_bytes_tipo_estrito():
    base = json.loads(pairing.make_envelope("o-dono", "pc", KEY, CID,
                                            1000))
    for ruim in (32.0, True, "32", None, 31, 33):
        obj = dict(base, key_bytes=ruim)
        with pytest.raises(PairingError):
            pairing.validar_envelope(json.dumps(obj))


# ---------- CAN-B4: ceremony_id UNIQUE persistente ----------

def test_b4_ceremony_id_unica_sem_sobrescrever(db_ok):
    store = PairingStore(db_ok)
    store.iniciar("o-dono", "pc1", 1000, _ceremony=CID)
    with pytest.raises(PairingError) as exc:
        store.iniciar("o-dono", "pc2", 1001, _ceremony=CID)
    assert "ceremony_id" in str(exc.value)  # falha TIPADA
    rec = store.conferir("pc1")
    assert rec["state"] == "RESERVA" and rec["ceremony_id"] == CID
    assert store.conferir("pc2") is None  # nada sobrescrito/criado
    store.close()
    # unicidade PERSISTENTE: sobrevive a reabertura
    store2 = PairingStore(db_ok)
    with pytest.raises(PairingError):
        store2.iniciar("o-dono", "pc3", 1002, _ceremony=CID)
    store2.close()


# ---------- CAN-B5: URI sqlite percent-codificada ----------

@pytest.mark.parametrize("nome", ["a#b", "a?b", "a%b", "a b",
                                  "aéb", "a%25b", "#"])
def test_b5_caminho_canonico_reabre_com_chars_especiais(tmp_path,
                                                        nome):
    raiz = tmp_path / nome
    raiz.mkdir()
    main_db = str(raiz / "main.db")
    pairing.criar_db_pareamento(main_db)
    store = PairingStore(main_db)
    store.iniciar("o-dono", "pc", 1000)
    store.close()
    store2 = PairingStore(main_db)  # REABRE no MESMO caminho
    assert store2.conferir("pc")["state"] == "RESERVA"
    store2.close()
    # e o db NAO apareceu em caminho truncado (ex.: antes do '?')
    assert not (tmp_path / "a").exists()


def test_b5_uri_rw_escapa_caminho_windows():
    uri = pairing._uri_rw("C:\\omni-teste\\a#b?c%d e\\"
                          "bridge_pairing.db")
    assert uri.startswith("file:") and uri.endswith("?mode=rw")
    corpo = uri[len("file:"):-len("?mode=rw")]
    for ch in ("#", "?", " ", "\\"):
        assert ch not in corpo
    assert "%25" in corpo  # o '%' original virou %25


def test_b5_mode_rw_preservado_com_hash(tmp_path):
    # ausente continua RECUSA mesmo com '#' no caminho (sem create)
    raiz = tmp_path / "x#y"
    raiz.mkdir()
    main_db = str(raiz / "main.db")
    with pytest.raises(PairingError):
        PairingStore(main_db)
    assert not pairing.fixed_pairing_db_path(main_db).exists()


# ---------- CAN-B6: integridade na abertura e na leitura ----------

def _injeta(database_path, device, fingerprint, state, ceremony=CID,
            created=1000, revoked=None):
    conn = sqlite3.connect(
        str(pairing.fixed_pairing_db_path(database_path)))
    conn.execute(
        "INSERT INTO pairing (device, owner, fingerprint, state,"
        " ceremony_id, created_ms, revoked_ms) VALUES (?,?,?,?,?,"
        "?,?)", (device, "o-dono", fingerprint, state, ceremony,
                 created, revoked))
    conn.commit()
    conn.close()


def test_b6_estado_invalido_recusado_na_abertura(db_ok):
    # repro do bloqueio 6: INVALID + fingerprint CORRESPONDENTE
    _injeta(db_ok, "pc", pairing._digest(KEY), "INVALID")
    with pytest.raises(PairingError):
        PairingStore(db_ok)


def test_b6_estado_invalido_recusado_na_leitura(db_ok):
    store = PairingStore(db_ok)  # abre limpo
    _injeta(db_ok, "pc", pairing._digest(KEY), "INVALID")
    with pytest.raises(PairingError):
        store.conferir("pc")
    with pytest.raises(PairingError):
        store.conferir_vinculo("pc", "o-dono", CID, KEY)
    store.close()


def test_b6_invariantes_por_estado(main_db):
    # RESERVA com fingerprint = violacao
    pairing.criar_db_pareamento(main_db)
    _injeta(main_db, "pc", FP_HEX, "RESERVA")
    with pytest.raises(PairingError):
        PairingStore(main_db)


def test_b6_revogado_sem_revoked_ms(main_db):
    pairing.criar_db_pareamento(main_db)
    _injeta(main_db, "pc", None, "REVOGADO", revoked=None)
    with pytest.raises(PairingError):
        PairingStore(main_db)


def test_b6_pendente_sem_fingerprint(main_db):
    pairing.criar_db_pareamento(main_db)
    _injeta(main_db, "pc", None, "PENDENTE")
    with pytest.raises(PairingError):
        PairingStore(main_db)


def test_b6_versao_do_banco_divergente(main_db):
    pairing.criar_db_pareamento(main_db)
    conn = sqlite3.connect(
        str(pairing.fixed_pairing_db_path(main_db)))
    conn.execute("PRAGMA user_version = 99")
    conn.commit()
    conn.close()
    with pytest.raises(PairingError):
        PairingStore(main_db)


def test_b6_reserva_nunca_corresponde_mesmo_injetando_fp(db_ok):
    # RESERVA legitima + conferencia com a chave: fingerprint NULL
    # NUNCA corresponde
    store = PairingStore(db_ok)
    store.iniciar("o-dono", "pc", 1000, _ceremony=CID)
    r = store.conferir_vinculo("pc", "o-dono", CID, KEY)
    assert r["corresponde"] is False
    assert r["divergencias"] == ["fingerprint"]
    store.close()


# ---------- cobertura: concorrencia REAL ----------

def test_concorrencia_real_threads_barreira(db_ok):
    """N threads DISPARAM juntas (barreira) sobre o MESMO device:
    exatamente UMA vence; as demais sao recusadas; nenhuma trava."""
    import threading
    n = 8
    barreira = threading.Barrier(n)
    resultados = []
    lock = threading.Lock()

    def worker(i):
        store = PairingStore(db_ok)
        try:
            barreira.wait(timeout=15)
            try:
                store.iniciar("o-dono", "pc", 1000 + i)
                with lock:
                    resultados.append("ok")
            except PairingError:
                with lock:
                    resultados.append("recusa")
        except threading.BrokenBarrierError:
            with lock:
                resultados.append("barreira")
        finally:
            store.close()

    threads = [threading.Thread(target=worker, args=(i,))
               for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert len(resultados) == n  # nenhuma thread travada
    assert resultados.count("ok") == 1  # EXATAMENTE 1 vencedor
    assert resultados.count("recusa") == n - 1
    store = PairingStore(db_ok)
    assert store.conferir("pc")["state"] == "RESERVA"
    store.close()


# ---------- cobertura: rollback de TENTATIVA NAO CONFIRMADA ----------
# (doubles levantam ANTES do commit real: NAO simulam power-loss no
# meio do commit - calibragem Dev A 18:04)

class _ConnRecusaCommit(sqlite3.Connection):
    """SEAM DE TESTE: o pedido de commit SEMPRE e recusado ANTES de
    gravar; rollback real."""

    def commit(self):
        raise sqlite3.OperationalError("commit recusado (injetado)")


def _fabrica_recusa_commit(*a, **kw):
    return sqlite3.connect(*a, factory=_ConnRecusaCommit, **kw)


def test_rollback_tentativa_nao_confirmada_reserva_reabertura_limpa(
        db_ok):
    store = PairingStore(db_ok, _fabrica_conn=_fabrica_recusa_commit)
    with pytest.raises(PairingError) as exc:
        store.iniciar("o-dono", "pc", 1000)
    assert "OperationalError" in str(exc.value)
    assert isinstance(exc.value.__cause__, sqlite3.OperationalError)
    store.close()
    store2 = PairingStore(db_ok)  # REABERTURA
    assert store2.conferir("pc") is None  # nada parcial persistiu
    store2.close()


def test_rollback_tentativa_nao_confirmada_revogacao_preserva(db_ok):
    base = PairingStore(db_ok)
    base.iniciar("o-dono", "pc", 1000)
    base.close()
    store = PairingStore(db_ok, _fabrica_conn=_fabrica_recusa_commit)
    with pytest.raises(PairingError):
        store.revogar("pc", "pc", 2000)
    store.close()
    store2 = PairingStore(db_ok)
    rec = store2.conferir("pc")
    assert rec["state"] == "RESERVA" and rec["revoked_ms"] is None
    store2.close()


# ---------- cobertura: rollback falho SEM perder a causa ----------

class _ConnRecusaAmbos(sqlite3.Connection):

    def commit(self):
        raise sqlite3.OperationalError("commit recusado (injetado)")

    def rollback(self):
        raise sqlite3.Error("rollback injetado")


def test_rollback_falho_preserva_causa(db_ok):
    def fabrica(*a, **kw):
        return sqlite3.connect(*a, factory=_ConnRecusaAmbos, **kw)
    store = PairingStore(db_ok, _fabrica_conn=fabrica)
    with pytest.raises(PairingError) as exc:
        store.iniciar("o-dono", "pc", 1000)
    msg = str(exc.value)
    assert "OperationalError" in msg  # causa do commit
    assert "rollback" in msg.lower()  # causa do rollback
    assert isinstance(exc.value.__cause__, sqlite3.OperationalError)
    store.close()


# ---------- cobertura: conexao fechada em excecao ----------

@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"),
                    reason="contagem de fd so em Linux (declarado)")
def test_conexoes_fechadas_em_excecao(main_db, tmp_path, monkeypatch):
    def nfds():
        return len(os.listdir("/proc/self/fd"))
    canon = pairing.fixed_pairing_db_path(main_db)
    canon.write_bytes(b"lixo nao sqlite")
    base = nfds()
    for _ in range(5):
        with pytest.raises(PairingError):
            PairingStore(main_db)
    assert nfds() <= base
    # falha na init da criacao: conexao fechada tambem; subdiretorio
    # NOVO por tentativa (nunca outro arquivo no diretorio canonico)
    def _falha(conn):
        raise sqlite3.Error("falha injetada")
    monkeypatch.setattr(pairing, "_schema", _falha)
    base = nfds()
    for i in range(5):
        sub = tmp_path / ("tentativa-%d" % i)
        sub.mkdir()
        p2 = sub / "main.db"
        p2.write_bytes(b"")
        with pytest.raises(PairingError):
            pairing.criar_db_pareamento(str(p2))
    assert nfds() <= base


# ---------- cobertura: varredura de segredo ----------

def test_varredura_de_segredo_em_saidas(tmp_path, monkeypatch, capsys):
    import base64
    b64 = base64.b64encode(KEY).decode()
    main_db = str(tmp_path / "main.db")
    _settings_double(monkeypatch, main_db)
    # envelope contem key_hex POR DESENHO; nunca pode ir a tela/erro
    env = pairing.make_envelope("o-dono", "pc", KEY, CID, 1000)
    assert KEY.hex() in env  # o material EXISTE (o teste nao e vacuo)
    # fluxos CLI completos
    pairing._main(["prog", "criar-db"])
    pairing._main(["prog", "iniciar", "--device", "pc", "--owner",
                   "o-dono"], _agora=lambda: 1000)
    pairing._main(["prog", "conferir", "--device", "pc"])
    pairing._main(["prog", "revogar", "--device", "pc"],
                  _stdin=io.StringIO("errado\n"), _agora=lambda: 2000)
    # excecoes de todos os validadores com material por perto
    erros = []
    for fn in (
            lambda: pairing.validar_envelope("x" * 5000),
            lambda: pairing.validar_envelope(
                json.dumps(dict(json.loads(env), key_hex="zz"))),
            lambda: pairing._digest(KEY[:31]),
            lambda: pairing.make_envelope("o-dono", "pc", KEY[:31],
                                          CID, 1000),
            lambda: pairing.generate_device_key(),
            lambda: pairing.formatar_fingerprint(KEY[:31])):
        try:
            fn()
        except PairingError as e:
            erros.append(str(e) + repr(e))
    assert len(erros) == 6  # todos recusaram (nao vacuo)
    out, err = capsys.readouterr()
    varredura = out + err + "".join(erros)
    assert KEY.hex() not in varredura
    assert b64 not in varredura
    assert KEY not in varredura.encode("utf-8", "ignore")


# ---------- cobertura: CLI comportamental (sem inspect.getsource) ----------

def test_cli_rejeita_opcao_desconhecida_e_valor_ausente(tmp_path,
                                                        monkeypatch):
    main_db = str(tmp_path / "main.db")
    _settings_double(monkeypatch, main_db)
    # subcomandos de emissao/ativacao NAO EXISTEM
    assert pairing._main(["prog", "emitir"]) == 2
    assert pairing._main(["prog", "ativar"]) == 2
    assert pairing._main(["prog", "desconhecido"]) == 2
    assert pairing._main(["prog"]) == 2
    # NENHUMA opcao de caminho existe (rejeitadas como desconhecidas)
    for opcao in ("--db-path", "--database-path", "--db", "--path",
                  "--root", "--dir"):
        assert pairing._main(["prog", "conferir", "--device", "pc",
                              opcao, "x"]) == 2, opcao
    # valor ausente
    assert pairing._main(["prog", "conferir", "--device"]) == 2
    assert pairing._main(["prog", "iniciar", "--device", "pc",
                          "--owner"]) == 2


def test_cli_conferir_inexistente_rc1(tmp_path, monkeypatch):
    main_db = str(tmp_path / "main.db")
    _settings_double(monkeypatch, main_db)
    pairing._main(["prog", "criar-db"])
    assert pairing._main(["prog", "conferir", "--device", "nix"]) == 1


# ---------- cobertura: generate_device_key com seam obrigatoria ----------

def test_generate_device_key_sem_seam_recusa():
    with pytest.raises(PairingError):
        pairing.generate_device_key()  # SEM seam: NAO autorizado
    chave = pairing.generate_device_key(
        _urandom=lambda n: bytes(range(n)))
    assert chave == KEY
    with pytest.raises(PairingError):
        pairing.generate_device_key(
            _urandom=lambda n: b"\x00" * (n - 1))


# ---------- v5: bloqueios 1-5 de 18:03 + calibragem 18:04 ----------

def test_v5_n1_erro_nunca_ecoa_conteudo_externo():
    # chave duplicada cujo NOME e o proprio material: o erro NUNCA
    # carrega o nome/valor da entrada
    marcador = KEY.hex()
    ruim = "{" + json.dumps(marcador) + ":1," + \
        json.dumps(marcador) + ":2}"
    with pytest.raises(PairingError) as exc:
        pairing.validar_envelope(ruim)
    assert marcador not in str(exc.value)
    assert marcador not in repr(exc.value)


def test_v5_n2_falha_apos_ddl_recusa_reabertura(main_db, monkeypatch):
    # injecao DENTRO de _schema, depois do DDL/PRAGMA real (repro N2)
    real = pairing._schema

    def _depois_do_ddl(conn):
        real(conn)
        raise sqlite3.OperationalError("injetado apos DDL/PRAGMA")
    monkeypatch.setattr(pairing, "_schema", _depois_do_ddl)
    with pytest.raises(PairingError):
        pairing.criar_db_pareamento(main_db)
    monkeypatch.setattr(pairing, "_schema", real)
    with pytest.raises(PairingError):
        PairingStore(main_db)  # artefato incompleto RECUSADO


def test_v5_n2_commit_recusado_recusa_reabertura(main_db):
    # pedido de commit recusado ANTES de gravar (tentativa nao
    # confirmada): artefato fica SEM user_version e a reabertura recusa
    with pytest.raises(PairingError):
        pairing.criar_db_pareamento(
            main_db, _fabrica_conn=_fabrica_recusa_commit)
    with pytest.raises(PairingError):
        PairingStore(main_db)
    # arquivo PERMANECE (nada apagado)
    assert pairing.fixed_pairing_db_path(main_db).exists()


def _db_manual(tmp_path, ddl, user_version=1):
    raiz = tmp_path
    main_db = str(raiz / "main.db")
    conn = sqlite3.connect(
        str(pairing.fixed_pairing_db_path(main_db)))
    conn.execute(ddl)
    conn.execute("PRAGMA user_version = %d" % user_version)
    conn.commit()
    conn.close()
    return main_db


def test_v5_n3_schema_sem_pk_nem_unique_recusado(tmp_path):
    # repro N3: user_version=1, tabela com as MESMAS colunas mas SEM
    # PK e SEM UNIQUE
    main_db = _db_manual(
        tmp_path,
        "CREATE TABLE pairing(device TEXT, owner TEXT,"
        " fingerprint TEXT, state TEXT, ceremony_id TEXT,"
        " created_ms INTEGER, revoked_ms INTEGER)")
    with pytest.raises(PairingError):
        PairingStore(main_db)


def test_v5_n3_schema_sem_unique_com_pk_recusado(tmp_path):
    main_db = _db_manual(
        tmp_path,
        "CREATE TABLE pairing(device TEXT PRIMARY KEY, owner TEXT"
        " NOT NULL, fingerprint TEXT, state TEXT NOT NULL,"
        " ceremony_id TEXT NOT NULL, created_ms INTEGER NOT NULL,"
        " revoked_ms INTEGER)")
    with pytest.raises(PairingError):
        PairingStore(main_db)


def test_v5_n3_tabela_ausente_recusado(tmp_path):
    main_db = _db_manual(tmp_path, "CREATE TABLE outra(x TEXT)")
    with pytest.raises(PairingError):
        PairingStore(main_db)


def test_v5_n4_revogar_recusa_linha_violada_sem_mutacao(db_ok):
    store = PairingStore(db_ok)
    store.iniciar("o-dono", "pc", 1000)
    # injecao direta na MESMA conexao (como o canario independente)
    store.conn.execute("UPDATE pairing SET state='INVALID'")
    store.conn.commit()
    antes = sqlite3.connect(
        str(pairing.fixed_pairing_db_path(db_ok))).execute(
        "SELECT state, revoked_ms FROM pairing WHERE device='pc'"
        ).fetchone()
    with pytest.raises(PairingError):
        store.revogar("pc", "pc", 2000)
    depois = sqlite3.connect(
        str(pairing.fixed_pairing_db_path(db_ok))).execute(
        "SELECT state, revoked_ms FROM pairing WHERE device='pc'"
        ).fetchone()
    assert antes == depois == ("INVALID", None)  # NADA mudou
    store.close()


def test_v5_n5_surrogate_isolado_e_pairing_error():
    for texto in ("\ud800", "abc\udfff", "\ud800" * 100):
        with pytest.raises(PairingError):
            pairing.validar_envelope(texto)


def test_v5_help_rc0(tmp_path, monkeypatch):
    main_db = str(tmp_path / "main.db")
    _settings_double(monkeypatch, main_db)
    assert pairing._main(["prog", "--help"]) == 0


# ---------- v6: bloqueios A/B de 18:21 ----------

def test_v6_a_indice_parcial_unique_recusado(tmp_path):
    # repro A: UNIQUE PARCIAL (WHERE state='PENDENTE') NAO protege
    # RESERVA; sem o fix, 2 RESERVAS com a MESMA ceremony_id entram
    main_db = str(tmp_path / "main.db")
    conn = sqlite3.connect(
        str(pairing.fixed_pairing_db_path(main_db)))
    conn.execute(
        "CREATE TABLE pairing ( device TEXT PRIMARY KEY,"
        " owner TEXT NOT NULL, fingerprint TEXT, state TEXT NOT NULL,"
        " ceremony_id TEXT NOT NULL, created_ms INTEGER NOT NULL,"
        " revoked_ms INTEGER)")
    conn.execute(
        "CREATE UNIQUE INDEX idx_ceremony_parcial ON pairing"
        " (ceremony_id) WHERE state='PENDENTE'")
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
    conn.close()
    with pytest.raises(PairingError):
        PairingStore(main_db)


def test_v6_a_schema_nao_canonico_recusado(tmp_path):
    # mesmas colunas/PK/UNIQUE mas texto divergente do canonico
    main_db = str(tmp_path / "main.db")
    conn = sqlite3.connect(
        str(pairing.fixed_pairing_db_path(main_db)))
    conn.execute(
        "CREATE TABLE pairing(device TEXT PRIMARY KEY, owner TEXT"
        " NOT NULL, fingerprint TEXT, state TEXT NOT NULL,"
        " ceremony_id TEXT NOT NULL UNIQUE, created_ms INTEGER"
        " NOT NULL, revoked_ms INTEGER)")
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
    conn.close()
    canonico = pairing._schema_sql_esperado()
    gravado = sqlite3.connect(
        str(pairing.fixed_pairing_db_path(main_db))).execute(
        "SELECT sql FROM sqlite_master WHERE name='pairing'"
        ).fetchone()[0]
    if gravado == canonico:
        pytest.skip("texto identico ao canonico neste sqlite"
                    " (coberto pelo teste de indice parcial)")
    with pytest.raises(PairingError):
        PairingStore(main_db)


def test_v6_b_profundidade_excessiva_e_pairing_error():
    # 1100 niveis em 2201 bytes: abaixo do teto de tamanho, mas alem
    # do limite de recursao do parser
    texto = "[" * 1100 + "1" + "]" * 1100
    assert len(texto.encode("utf-8")) <= pairing.MAX_ENVELOPE_BYTES
    with pytest.raises(PairingError) as exc:
        pairing.validar_envelope(texto)
    assert "profunda" in str(exc.value)
    with pytest.raises(PairingError):
        pairing.validar_envelope("{" * 2000)


def test_v7_string_com_fecha_bracket_nao_derruba_contador():
    # ressalva 1 do OK da v6: ']' dentro de string derrubava o contador
    # ingenuo e a estrutura profunda PASSAVA pelo limite (SUBestimacao).
    # Estrutura real: objeto (1) + 40 listas = 41 > 32. Na v6 o contador
    # chegava so a 21 (1 - 20 da string + 40) e a recusa vinha por outro
    # motivo; na v7 o scanner ignora a string e recusa por profundidade.
    texto = ('{"a": "' + "]" * 20 + '", "b": ' + "[" * 40 + "1"
             + "]" * 40 + "}")
    assert len(texto.encode("utf-8")) <= pairing.MAX_ENVELOPE_BYTES
    with pytest.raises(PairingError) as exc:
        pairing.validar_envelope(texto)
    assert "profunda" in str(exc.value)


def test_v7_string_com_abre_bracket_nao_dispara_falso_positivo():
    # '[' dentro de string NAO pode disparar o limite: o texto e raso
    # (profundidade 1); a recusa tem que vir da validacao de CAMPOS,
    # nunca da profundidade. Na v6 o contador ingenuo recusava por
    # "profunda" (falso positivo).
    texto = '{"v": "' + "[" * 100 + '"}'
    with pytest.raises(PairingError) as exc:
        pairing.validar_envelope(texto)
    assert "profunda" not in str(exc.value)
    assert "campos" in str(exc.value)


def test_v7_escape_antes_de_fecho_de_string():
    # \" dentro de string NAO fecha a string: o '}' seguinte continua
    # dentro dela e nao decrementa. Texto raso; recusa por campos.
    texto = '{"v": "a\\"}' + "}" * 5 + '"}'
    with pytest.raises(PairingError) as exc:
        pairing.validar_envelope(texto)
    assert "profunda" not in str(exc.value)
