"""config no formato G (null onde desconhecido), sources.status derivado do dado persistido sem inventar ao_vivo,
salvar_chave nao_suportado. Offline. O contrato da G e DADO externo: aqui so valem os nomes de campo, nao as frases de autoridade."""
import json
import sqlite3
import pytest
from engine.ui import protocol as p
from engine.ops.backup_retention import RETENTION_DAYS

NOW = 1_800_000_000_000   # ms


def _db(extra=""):
    c = sqlite3.connect(":memory:")
    c.executescript(open("engine/storage/schema.sql").read())
    return c


EXP = {"Deriv": {"R_100"}, "RSS": {"x"}}


def src(c, live=frozenset(), now=NOW, exp=EXP):
    return {f["nome"]: f for f in p.topic_sources(c, now_ms=now, live=live, expected=exp)["fontes"]}


def test_config_legado_por_padrao_e_estendido_so_com_flag(monkeypatch):
    c = _db()
    assert set(p.topic_config(c)) == {"chaves_configuradas", "alerta_queda_whatsapp"}    # default OFF: so conjunto legado
    assert p.CONFIG_EXTENDED_ENABLED is False and p.SOURCES_TOPIC_ENABLED is False
    monkeypatch.setattr(p, "CONFIG_EXTENDED_ENABLED", True)
    cfg = p.topic_config(c)
    assert cfg["conexoes"] == {"google": None, "deriv": None}
    assert cfg["chaves"] == {"agentes": None, "zep": None}
    assert cfg["termos"] == {"cboe": None}
    assert cfg["backup"] == {"destino": "drive_privado", "retencao_dias": 30} and RETENTION_DAYS == 30   # politica declarada
    assert cfg["chaves_configuradas"] is None and cfg["alerta_queda_whatsapp"] is None
    assert not p._has_secret_key({"config": cfg})


CHAVES = {"nome", "estado", "ultima_coleta_at", "dado_idade_s", "coleta_status"}


def _tick(c, ep, rec):
    c.execute("INSERT INTO ticks(symbol,epoch,quote,pip_size,received_ms) VALUES('R_100',?,1.0,NULL,?)", (ep, rec))


def test_sem_dado_e_desconhecido_sem_dados_e_fonte_nunca_omitida():
    f = src(_db())
    assert set(f) == {"Deriv", "RSS"}
    for v in f.values():
        assert set(v) == CHAVES and v["estado"] == "desconhecido" and v["coleta_status"] == "sem_dados"
        assert v["ultima_coleta_at"] is None and v["dado_idade_s"] is None


def test_ativo_so_com_prova_coleta_fresca_e_dado_fresco():
    c = _db()
    ep = NOW // 1000
    _tick(c, ep - 10, NOW - 5000)
    v = src(c)["Deriv"]
    assert (v["estado"], v["coleta_status"]) == ("desconhecido", "nao_verificada")      # cache fresco sem prova: neutro
    assert v["dado_idade_s"] == 10 and v["ultima_coleta_at"] == NOW - 5000
    v = src(c, live={"Deriv"})["Deriv"]
    assert (v["estado"], v["coleta_status"]) == ("ativo", "verificada")
    assert src(c, live={"RSS"})["Deriv"]["estado"] == "desconhecido"                # prova de outra fonte nao vale
    # dado fresco mas coleta velha (received_ms antigo): nao e ativo
    c2 = _db(); _tick(c2, ep - 10, NOW - 600_000)
    assert src(c2, live={"Deriv"})["Deriv"]["estado"] == "atrasado"


def test_atrasado_por_dado_velho_com_tolerancia_por_fonte_e_ultima_coleta_nao_e_epoch_de_evento():
    c = _db()
    ep = NOW // 1000
    _tick(c, ep - 10, NOW - 5000)
    assert src(c, live={"Deriv"}, now=NOW + 400_000)["Deriv"]["estado"] == "atrasado"   # Deriv tol 300s
    assert src(c, now=NOW + 400_000)["Deriv"]["estado"] == "atrasado"                   # dado velho, sem prova
    assert src(c, now=NOW + 400_000)["Deriv"]["coleta_status"] == "nao_verificada"


def test_caido_so_com_evidencia_positiva_nunca_por_falta_de_dados():
    c = _db()
    assert all(v["estado"] == "desconhecido" for v in src(c).values())
    r = {f["nome"]: f for f in p.topic_sources(c, now_ms=NOW, falhas={"RSS"})["fontes"]}
    assert r["RSS"]["estado"] == "caido" and r["Deriv"]["estado"] == "desconhecido"


def test_futuro_tabela_ausente_e_erro_sqlite_sao_distintos():
    c = _db()
    _tick(c, NOW // 1000 + 500, NOW + 500_000)
    assert src(c, live={"Deriv"})["Deriv"]["coleta_status"] == "sem_dados"     # futuro nao e dado
    c.execute("DROP TABLE ticks")
    assert src(c, live={"Deriv"})["Deriv"]["coleta_status"] == "sem_dados"     # tabela ausente
    class Boom:
        def execute(self, *a, **k): raise sqlite3.DatabaseError("disk I/O error")
    fs = p.topic_sources(Boom(), now_ms=NOW)["fontes"]
    assert {(f["estado"], f["coleta_status"]) for f in fs} == {("desconhecido", "indisponivel")}   # erro != sem dados


def test_calendario_ausente_sem_alegar_coletor_saudavel():
    assert "Calendario" not in src(_db())          # so ausencia; nao afirma nada sobre o coletor de calendario


def test_sources_status_gated_off_por_padrao_e_meta_sem_observed_at_quando_ligado():
    c = _db()
    s = p.snapshot(c, now_ms=NOW)
    assert "sources.status" not in s["data"] and "sources.status" not in s["meta"]      # nao entra no snapshot
    s = p.snapshot(c, now_ms=NOW, sources_enabled=True)
    assert s["meta"]["sources.status"] == {"sampled_at": NOW, "observed_at": None, "source_status": "db_local_derivado"}
    assert all(f["coleta_status"] == "sem_dados" for f in s["data"]["sources.status"]["fontes"])


def test_salvar_chave_e_set_mode_nao_suportado_sem_eco(tmp_path):
    path = str(tmp_path / "c.sqlite")
    sqlite3.connect(path).executescript(open("engine/storage/schema.sql").read())
    for d in ({"cmd": "salvar_chave", "alvo": "zep", "chave": "SYNTH-SECRET-1"},
              {"cmd": "config.salvar_chave", "alvo": "zep", "chave": "SYNTH-SECRET-1"},
              {"cmd": "set_mode", "modo": "REAL"}):
        out = p.handle_message(path, json.dumps({"topic": "command", "data": d}))
        assert out["data"]["ok"] is False and out["data"]["erro"] == "nao_suportado" and out["data"]["recebido"] is False
        assert "SYNTH-SECRET" not in json.dumps(out)


def test_ativo_exige_dado_valido_mesma_linha_e_rss_nunca_ativo():
    ep = NOW // 1000
    for dado in (ep + 500, None, "lixo"):                      # coleta valida + dado futuro / ausente / invalido
        c = _db()
        c.execute("DROP TABLE ticks")
        c.execute("CREATE TABLE ticks (symbol TEXT, epoch, quote REAL, pip_size, received_ms INTEGER)")
        c.execute("INSERT INTO ticks VALUES('R_100',?,1.0,NULL,?)", (dado, NOW - 1000))
        v = src(c, live={"Deriv"})["Deriv"]
        assert v["estado"] == "desconhecido" and v["dado_idade_s"] is None and v["ultima_coleta_at"] == NOW - 1000
    # evidencias de linhas diferentes nao se combinam: coleta mais recente tem dado futuro; linha antiga tem dado bom
    c = _db()
    _tick(c, ep - 10, NOW - 200_000)
    _tick(c, ep + 900, NOW - 1000)
    v = src(c, live={"Deriv"})["Deriv"]
    assert v["estado"] == "desconhecido" and v["dado_idade_s"] is None
    # RSS: coleta fresca + prova nunca vira ativo e nao tem idade de conteudo
    c = _db()
    c.execute("CREATE TABLE news_sentiment_items (source TEXT NOT NULL, link TEXT NOT NULL, title TEXT NOT NULL, published TEXT NOT NULL, sentiment INTEGER NOT NULL, fetched_at INTEGER NOT NULL, PRIMARY KEY (source, link))")
    c.execute("INSERT INTO news_sentiment_items(source,link,title,published,sentiment,fetched_at) VALUES('x','l','t','p',0,?)", (ep - 5,))
    v = src(c, live={"RSS"})["RSS"]
    assert v["estado"] == "desconhecido" and v["dado_idade_s"] is None and v["ultima_coleta_at"] == (ep - 5) * 1000
    assert v["coleta_status"] == "verificada"


def test_escopo_por_ativo_conservador_empate_e_falhas_sem_coleta():
    ep = NOW // 1000
    c = _db()
    c.execute("DROP TABLE ticks")
    c.execute("CREATE TABLE ticks (symbol TEXT, epoch, quote REAL, pip_size, received_ms INTEGER)")
    c.execute("INSERT INTO ticks VALUES('R_100',?,1.0,NULL,?)", (ep - 10, NOW - 1000))
    c.execute("INSERT INTO ticks VALUES('R_50',?,1.0,NULL,?)", (ep - 1000, NOW - 1000))   # um ativo fresco, outro atrasado
    v = src(c, live={"Deriv"}, exp={"Deriv": {"R_100", "R_50"}})["Deriv"]
    assert v["estado"] == "atrasado" and v["dado_idade_s"] == 1000                        # pior ativo manda
    # dois ativos, um sem dado valido: sem idade, nunca ativo
    c.execute("INSERT INTO ticks VALUES('R_25',NULL,1.0,NULL,?)", (NOW - 1000,))
    v = src(c, live={"Deriv"}, exp={"Deriv": {"R_100", "R_50", "R_25"}})["Deriv"]
    assert v["estado"] != "ativo" and v["dado_idade_s"] is None
    # empate de coleta na mesma linha de ativo: resultado independe da ordem de insercao
    r = []
    for ordem in ((ep - 5, None), (None, ep - 5)):
        d = _db(); d.execute("DROP TABLE ticks")
        d.execute("CREATE TABLE ticks (symbol TEXT, epoch, quote REAL, pip_size, received_ms INTEGER)")
        for e in ordem:
            d.execute("INSERT INTO ticks VALUES('R_100',?,1.0,NULL,?)", (e, NOW - 1000))
        r.append(src(d, live={"Deriv"})["Deriv"])
    assert r[0] == r[1] and r[0]["estado"] == "ativo"                                       # desempate: dado valido
    # caido/falhas com live mas SEM coleta: nao vira verificada
    f = {x["nome"]: x for x in p.topic_sources(_db(), now_ms=NOW, live={"RSS"}, falhas={"RSS"})["fontes"]}
    assert f["RSS"]["estado"] == "caido" and f["RSS"]["coleta_status"] == "sem_dados"


def test_repro_dev_a_ativo_old_atrasado_com_501_novos_nao_some_e_cobertura_ausente_nao_e_ativo():
    ep = NOW // 1000
    c = _db(); c.execute("DROP TABLE ticks")
    c.execute("CREATE TABLE ticks (symbol TEXT, epoch, quote REAL, pip_size, received_ms INTEGER)")
    c.execute("INSERT INTO ticks VALUES('OLD',?,1.0,NULL,?)", (ep - 5000, NOW - 5_000_000))
    for i in range(501):
        c.execute("INSERT INTO ticks VALUES('NEW',?,1.0,NULL,?)", (ep - 5, NOW - 1000 - i))
    exp = {"Deriv": {"OLD", "NEW"}}
    v = src(c, live={"Deriv"}, exp=exp)["Deriv"]
    assert v["estado"] == "atrasado" and v["dado_idade_s"] == 5000          # OLD nao some
    assert src(c, live={"Deriv"}, exp={"Deriv": {"NEW"}})["Deriv"]["estado"] == "ativo"
    # ativo esperado SEM nenhuma linha: cobertura ausente => nunca ativo
    assert src(c, live={"Deriv"}, exp={"Deriv": {"NEW", "FALTA"}})["Deriv"]["estado"] == "desconhecido"
    # sem conjunto esperado (config nao ligada): amostra global nunca vira saude total
    assert src(c, live={"Deriv"}, exp=None)["Deriv"]["estado"] != "ativo"
