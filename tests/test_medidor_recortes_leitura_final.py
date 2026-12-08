"""Leitura final do medidor de acerto com recortes (mutantes que morrem):

- (a) rota sem a chave 'recortes' no corpo => T1 falha;
- (b) relay._acerto_cache sem 'recortes' no dict => T3 falha;
- (c) por_agente com agente errado ou balde 'all' => T1 falha.

Producao ja verificada; este arquivo apenas leitura (rota GET
/continuo/medidor-acerto e engine.application.forex_demo_relay._acerto_cache).
"""
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from engine.api.continuo_readonly import create_app
import engine.storage.medidor_acerto as medidor_mod
from engine.storage.medidor_acerto import MEDIDOR_ACERTOS_DDL
from tests.helpers.db_real import abre_db_real

EPOCH_A = 1700001000  # operacao ganha
EPOCH_B = 1700004600  # operacao perdida


@pytest.fixture(autouse=True)
def _reseta_cache_medidor():
    medidor_mod._medidor_cache = None
    yield
    medidor_mod._medidor_cache = None


def _semear_db(caminho):
    conn = abre_db_real(str(caminho))
    conn.execute(MEDIDOR_ACERTOS_DDL)
    conn.execute(
        "INSERT INTO signals(id,symbol,epoch,regime,indicators) VALUES(1,'frxEURUSD',1,'test','{}')"
    )
    conn.execute(
        "INSERT INTO decisions(id,signal_id,direction,payout,duration_s,approved,stake,reasons) "
        "VALUES(1,1,'CALL',0.8,900,1,1,'[]')"
    )
    conn.execute(
        "INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) "
        "VALUES(1,111,1,1700000000,900,'won')"
    )
    conn.execute(
        "INSERT INTO journal(ts,kind,payload) VALUES(1,'result',?)",
        (json.dumps({
            "contract_id": 111,
            "profit": 0.74,
            "epoch_close": EPOCH_A,
            "won": True,
            "status": "settled",
        }),),
    )
    conn.execute(
        "INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) "
        "VALUES(1,'agente_x',1,0.9,'r')"
    )

    conn.execute(
        "INSERT INTO signals(id,symbol,epoch,regime,indicators) VALUES(2,'frxEURUSD',1,'test','{}')"
    )
    conn.execute(
        "INSERT INTO decisions(id,signal_id,direction,payout,duration_s,approved,stake,reasons) "
        "VALUES(2,2,'PUT',0.8,900,1,1,'[]')"
    )
    conn.execute(
        "INSERT INTO orders(decision_id,contract_id,buy_price,epoch_open,duration_s,status) "
        "VALUES(2,222,1,1700004600,900,'lost')"
    )
    conn.execute(
        "INSERT INTO journal(ts,kind,payload) VALUES(2,'result',?)",
        (json.dumps({
            "contract_id": 222,
            "profit": -1.0,
            "epoch_close": EPOCH_B,
            "won": False,
            "status": "settled",
        }),),
    )
    conn.execute(
        "INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale) "
        "VALUES(2,'agente_x',1,0.9,'r')"
    )
    conn.commit()
    conn.close()


def _hora_utc(epoch):
    return datetime.fromtimestamp(epoch, tz=timezone.utc).hour


def test_t1_rota_expoe_recortes_com_resumo_por_par_hora_direcao_e_agente(tmp_path):
    db = tmp_path / "omni.sqlite"
    _semear_db(db)

    client = TestClient(create_app(database_path=str(db)))
    resposta = client.get("/continuo/medidor-acerto")
    assert resposta.status_code == 200
    corpo = resposta.json()

    assert "segmentos" in corpo

    recortes = corpo["recortes"]
    por_par = recortes["por_par"]["frxEURUSD"]
    assert por_par["n"] == 2
    assert por_par["wins"] == 1
    assert por_par["losses"] == 1

    assert recortes["por_direcao"]["CALL"]["n"] == 1
    assert recortes["por_direcao"]["PUT"]["n"] == 1

    assert recortes["por_agente"]["agente_x"]["n"] == 2

    hora_certa = _hora_utc(EPOCH_A)
    chaves_por_hora = list(recortes["por_hora"].keys())
    assert str(hora_certa) in chaves_por_hora
    assert recortes["por_hora"][str(hora_certa)]["n"] == 1


def test_t2a_rota_devolve_200_com_recortes_vazios_com_db_corrompido(tmp_path):
    # Fail-soft interno da medicao (pre-existente): DB corrompido resulta em cortes vazios.
    db_corrompido = tmp_path / "corrompido.sqlite"
    db_corrompido.write_bytes(b"nao e sqlite")

    client = TestClient(create_app(database_path=str(db_corrompido)))
    resposta = client.get("/continuo/medidor-acerto")
    assert resposta.status_code == 200
    dados = resposta.json()
    assert dados["recortes"]["resumo"]["operacoes"] == 0


def test_t2b_rota_devolve_503_com_db_ausente(tmp_path):
    # Fail-closed da rota via ValueError database_required.
    db_ausente = tmp_path / "inexistente.sqlite"

    client = TestClient(create_app(database_path=str(db_ausente)))
    resposta = client.get("/continuo/medidor-acerto")
    assert resposta.status_code == 503


def test_t3_relay_cache_devolve_recortes_e_none_em_casos_de_falha(tmp_path):
    import engine.application.forex_demo_relay as relay

    db = tmp_path / "omni.sqlite"
    _semear_db(db)
    db_corrompido = tmp_path / "corrompido.sqlite"
    db_corrompido.write_bytes(b"nao e sqlite")

    relay._ACERTO_CACHE.clear()
    resultado = relay._acerto_cache(str(db), 1000.0)
    assert resultado is not None
    assert resultado["recortes"]["por_par"]["frxEURUSD"]["n"] == 2

    relay._ACERTO_CACHE.clear()
    assert relay._acerto_cache(None, 1000.0) is None

    relay._ACERTO_CACHE.clear()
    assert relay._acerto_cache(str(db_corrompido), 1000.0) is None
