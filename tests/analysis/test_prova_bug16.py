"""Testes do instrumento do bug 16 (captura agregada e delta).

Fixtures sinteticas; sem rede, sem motor e sem dado de campo. A
captura roda contra banco e saldo.json temporarios com
identificadores plantados para provar que nada deles vaza na saida.
"""
import json
import sqlite3

from analysis import prova_bug16


def _leitura(saldo, settles, wins, losses, profit, contrato=False,
             balance_after=999.0, payout=1.85, stake=1.0, bought=0):
    return {
        "saldo_demo": saldo,
        "contrato_aberto_presente": contrato,
        "ultimo_buy": {"balance_after": balance_after, "payout": payout,
                       "stake": stake},
        "stats": {"wins_total": wins, "losses_total": losses},
        "db_settled": {"n": settles},
        "db_ultimo_settle": {"profit": profit},
        "erros_bought_unrecorded": bought,
    }


def test_delta_win_uma_unica_vez():
    pre = _leitura(999.0, 10, 4, 6, -1.0, contrato=True)
    pos60 = _leitura(1000.85, 11, 5, 6, 0.85)
    pos5m = _leitura(1000.85, 11, 5, 6, 0.85)
    rel = prova_bug16.avalia_delta(pre, pos60, pos5m)
    assert rel["veredito"] == "PASS"
    assert rel["lado"] == "win"
    assert rel["delta_settles"] == 1
    assert rel["credito_saldo"] == 1.85
    assert rel["motivos"] == []


def test_delta_loss_uma_unica_vez():
    pre = _leitura(999.0, 10, 4, 6, 0.85, contrato=True)
    pos60 = _leitura(999.0, 11, 4, 7, -1.0)
    pos5m = _leitura(999.0, 11, 4, 7, -1.0)
    rel = prova_bug16.avalia_delta(pre, pos60, pos5m)
    assert rel["veredito"] == "PASS"
    assert rel["lado"] == "loss"
    assert rel["credito_saldo"] == 0
    assert rel["credito_esperado"] == 0


def test_delta_duplicado_detectado():
    pre = _leitura(999.0, 10, 4, 6, -1.0, contrato=True)
    pos60 = _leitura(1000.85, 11, 5, 6, 0.85)
    pos5m = _leitura(1002.70, 12, 6, 6, 0.85)
    rel = prova_bug16.avalia_delta(pre, pos60, pos5m)
    assert rel["veredito"] == "FAIL"
    assert "settle_duplicado" in rel["motivos"]


def test_delta_orfao_detectado():
    pre = _leitura(999.0, 10, 4, 6, -1.0, contrato=True)
    pos60 = _leitura(999.0, 10, 4, 6, -1.0)
    pos5m = _leitura(999.0, 10, 4, 6, -1.0)
    rel = prova_bug16.avalia_delta(pre, pos60, pos5m)
    assert rel["veredito"] == "FAIL"
    assert "settle_orfao" in rel["motivos"]


def test_delta_saldo_divergente_reprova():
    pre = _leitura(999.0, 10, 4, 6, -1.0, contrato=True)
    pos60 = _leitura(1000.00, 11, 5, 6, 0.85)
    pos5m = _leitura(1000.00, 11, 5, 6, 0.85)
    rel = prova_bug16.avalia_delta(pre, pos60, pos5m)
    assert rel["veredito"] == "FAIL"
    assert "delta_saldo_inesperado" in rel["motivos"]


def test_delta_campo_ausente_reprova():
    pre = _leitura(999.0, 10, 4, 6, -1.0, contrato=True)
    pos60 = _leitura(None, 11, 5, 6, 0.85)
    pos5m = _leitura(1000.85, 11, 5, 6, 0.85)
    rel = prova_bug16.avalia_delta(pre, pos60, pos5m)
    assert rel["veredito"] == "FAIL"
    assert "campo_obrigatorio_ausente" in rel["motivos"]


def test_extrai_captura_com_prefixo_e_json_puro():
    leitura = {"saldo_demo": 1000.85}
    texto = "ruido\nCAPTURA_BUG16 " + json.dumps(leitura) + "\n"
    assert prova_bug16.extrai_captura(texto) == leitura
    assert prova_bug16.extrai_captura(json.dumps(leitura)) == leitura


def test_captura_agregada_sem_identificadores(tmp_path):
    base = tmp_path / "instalacao"
    (base / "data").mkdir(parents=True)
    (base / "work").mkdir()
    (base / "VERSION").write_text("0.0.0-teste\n", encoding="utf-8")
    (base / "work" / "saldo.json").write_text(json.dumps({
        "saldo_demo": 1000.85, "fonte": "balance_boot",
        "settles_aplicados": ["id-plantado-1", "id-plantado-2"],
    }), encoding="utf-8")
    con = sqlite3.connect(base / "data" / "omni.db")
    con.execute("CREATE TABLE order_intents (state TEXT,"
                " settle_profit REAL, settle_epoch INTEGER,"
                " contract_ref TEXT)")
    con.executemany(
        "INSERT INTO order_intents VALUES (?, ?, ?, ?)",
        [("settled", 0.85, 100, "contrato-plantado-1"),
         ("settled", -1.0, 90, "contrato-plantado-2"),
         ("resolved_no_buy", None, None, "contrato-plantado-3")])
    con.execute("CREATE TABLE forex_demo_terminal_outbox (digest TEXT)")
    con.executemany("INSERT INTO forex_demo_terminal_outbox VALUES (?)",
                    [("digest-a",), ("digest-a",), ("digest-b",)])
    con.commit()
    con.close()

    leitura = prova_bug16.coletar("base", str(base), "http://127.0.0.1:9")
    saida = json.dumps(leitura, ensure_ascii=False)
    assert "plantado" not in saida
    assert leitura["db_settled"] == {"n": 2, "wins": 1, "losses": 1,
                                     "soma_profit": -0.15}
    assert leitura["db_ultimo_settle"] == {"profit": 0.85}
    assert leitura["db_outbox_digests_distintos"] == 2
    assert leitura["saldo_json_settles_aplicados_len"] == 2
    assert leitura["saldo_json"]["saldo_demo"] == 1000.85
