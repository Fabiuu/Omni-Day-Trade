# painel v3 (Driver 05:12 bloqueios 1+2 e menor; decisão registrada):
# API somente-leitura do ensaio + proxy local + modo readonly por flag.
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[1]
CFG = (REPO / 'web' / 'app' / 'config' / 'config-extras.tsx').read_text(encoding='utf-8')


@pytest.fixture()
def client(tmp_path):
    from engine.storage.db import connect
    db_path = tmp_path / "ensaio.sqlite"
    with closing(connect(str(db_path))):
        pass  # schema real criado pelo proprio app; conexao fechada explicita (decisão registrada: sem close, o sqlite3 fecha no GC e o checkpoint WAL cai no meio do teste)
    from engine.api.painel_readonly import create_app
    app = create_app(database_path=str(db_path),
                     host_root=str(tmp_path / "work"))
    return TestClient(app), db_path


def test_v3_gets_do_painel_respondem(client):
    c, _ = client
    for rota in ("/status", "/live", "/scoreboard", "/curve",
                 "/preview-meta", "/api/shadow/confidence",
                 "/api/shadow/validation"):
        r = c.get(rota)
        assert r.status_code == 200, (rota, r.status_code)
    r = c.get("/api/shadow/structure", params={"symbol": "R_100"})
    assert r.status_code == 200
    assert c.get("/preview-meta").json() == {"synthetic": False}


def test_v3_sem_rotas_de_controle(client):
    c, _ = client
    for rota in ("/stop", "/start"):
        assert c.post(rota).status_code in (404, 405), rota
        assert c.get(rota).status_code in (404, 405), rota


def test_v3_conexao_e_realmente_somente_leitura(client):
    from engine.api.painel_readonly import _conexao_ro
    _, db_path = client
    conn = _conexao_ro(str(db_path))
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO engine_state(key,value) VALUES('x','1')")
    conn.close()


def test_v3_nao_deixa_estado_global_no_main(client):
    import engine.api.main as m
    antes = m._db
    c, _ = client
    assert c.get("/status").status_code == 200
    assert m._db is antes


def test_v3_db_intocado_depois_das_consultas(client):
    c, db_path = client
    antes = db_path.read_bytes()
    for rota in ("/status", "/live", "/scoreboard", "/curve"):
        c.get(rota)
    assert db_path.read_bytes() == antes


def test_v3_launcher_sobe_api_como_filha_e_medicao_cobre():
    src = (REPO / "ops" / "painel" / "iniciar-painel.ps1").read_text(
        encoding="utf-8-sig")
    assert "[int]$ApiPorta=0" in src
    # v5 (Driver 05:53): a API sobe pelo entrypoint canonico
    # engine.api.painel_readonly_main (log sem console sob pythonw).
    assert "engine.api.painel_readonly_main" in src
    # o factory mora no entrypoint (APP_FACTORY + factory=True);
    # o uvicorn CLI NAO pode ser o caminho (morre sob pythonw).
    assert "'-m','uvicorn'" not in src
    assert "$env:OMNIDAYT_DB=$ApiLeituraDb" in src
    assert "api_pid" in src
    assert "Stop-Process -Id $api.Id" in src
    assert "API do ensaio nao respondeu em 60s" in src


def test_v3_launcher_edge_x86_sem_barra_literal():
    # Driver 05:12 (menor): candidato x86 tinha barra antes do cifrao.
    src = (REPO / "ops" / "painel" / "iniciar-painel.ps1").read_text(
        encoding="utf-8-sig")
    assert "\\${env:ProgramFiles(x86)}" not in src
    assert '"${env:ProgramFiles(x86)}\\Microsoft\\Edge\\Application\\msedge.exe"' in src
    src.encode("ascii")


def test_v3_pagina_usa_proxy_local_e_modo_por_flag():
    src = CFG  # reapontado p/ engrenagem, lote aprovado 04/12
    # GETs sempre pelo proxy local; modo vem de /api/painel/mode;
    # POSTs /start,/stop preservados mas travados no modo readonly
    # (modo de execucao, NAO remocao - decisão registrada).
    assert "fetch('/api/painel/mode')" in src
    assert "fetch('/api/painel' + p)" in src
    assert "fetch('/api/painel/shadow/structure?symbol=frxEURUSD')" in src
    assert "disabled={readonly}" in src
    assert "if (readonlyRef.current) return;" in src
    assert "fetch(legadoApi + '/stop'" in src  # feature mantida p/ modo completo
    assert "fetch(legadoApi + '/start'" in src


def test_v3_proxy_tem_whitelist_fechada_e_recusa_escrita():
    src = (REPO / "web" / "app" / "api" / "painel" / "[...path]"
           / "route.ts").read_text()
    for caminho in ("'status'", "'live'", "'scoreboard'", "'curve'",
                    "'preview-meta'", "'shadow/structure'",
                    "'shadow/confidence'", "'shadow/validation'"):
        assert caminho in src, caminho
    assert "status: 405" in src
    assert "status: 404" in src
    # nenhum proxy de escrita ou controle
    assert "'/stop'" not in src and "'/start'" not in src
    assert "method:" not in src  # so GET e proxyado


def test_v3_rota_de_modo_le_flag_de_execucao():
    src = (REPO / "web" / "app" / "api" / "painel" / "mode"
           / "route.ts").read_text()
    assert "OMNIDAYT_PAINEL_READONLY" in src
    assert "readonly" in src


def test_v3_launcher_padrao_readonly_e_modo_completo_por_flag():
    # decisão registrada: readonly = modo de execucao (flag), padrao SEGURO
    # (somente leitura); -ModoCompleto so para o app final do dono.
    src = (REPO / "ops" / "painel" / "iniciar-painel.ps1").read_text(
        encoding="utf-8-sig")
    assert "[switch]$ModoCompleto" in src
    assert "$env:OMNIDAYT_PAINEL_READONLY='1'" in src
    assert "$env:OMNIDAYT_PAINEL_READONLY='0'" in src


def test_v3_orbita_sem_sobreposicao_e_sem_faixa_branca():
    # Driver 05:18 (screenshot v2): faixa branca abaixo do painel e
    # legendas sobrepostas. ui-v7 (ordem explicita ddecisão registrada,
    # relay 15:12:58): a orbita SAIU DE VEZ - a fileira de 11 e a
    # unica; o que resta deste teste e a grade 190px e o fundo 100vh.
    tsx = (REPO / "web" / "app" / "ForexStatusPanel.tsx").read_text()
    css = (REPO / "web" / "app" / "v7.css").read_text()
    assert "v7-orbit" not in tsx
    assert "v7-orbit" not in css
    assert "v7-pets-row" in CFG  # reapontado p/ engrenagem, lote aprovado 04/12
    # geometria nova aprovada (rodada 3 da Muse, 04/12)
    assert "grid-template-rows:40px 88px minmax(0,1fr) 65px 18px" in css
    # seletor atual mantém o strip de erros posicionado no palco.
    assert ".v7-erros-aba{position:absolute;right:22px;bottom:36px;z-index:30}" in css
    # altura fixa 720 saiu na geometria nova; segue height:100vh;overflow:hidden (abaixo); ajuste do lote aprovado pelo dono (04/12)
    assert "height:100vh;overflow:hidden" in css  # ui3: sem rolagem de pagina
    # sem animacao/render loop (decisão registrada): nada disso no painel
    for proibido in ("requestAnimationFrame", "@keyframes", "animation:",
                     "setInterval(refresh, 1000)", "setInterval(refresh, 500)"):
        assert proibido not in tsx, proibido
        assert proibido not in css, proibido


def test_v3_badges_curtos_e_accordion_escuro():
    # decisão registrada: badges encurtados nas pontas da orbita e
    # accordion "Paineis anteriores" no tema escuro.
    tsx = (REPO / "web" / "app" / "ForexStatusPanel.tsx").read_text()
    css = (REPO / "web" / "app" / "v7.css").read_text()
    assert "if (a.role === 'gate') return 'Gate';" in CFG  # reapontado p/ engrenagem, lote aprovado 04/12
    assert "if (a.role === 'confidence_modifier') return 'Ajuste';" in CFG
    assert "'Gate de entrada'" not in tsx
    assert "'Gate de entrada'" not in CFG
    assert ".legacy section{color:#dbe3f5;background:#101225" in css
    # Hibana/Mamoru: arte NAO existe na branch ui/maquete-v7 (9
    # mascotes la); placeholder mantido (decisão registrada).
    assert "ARTE PENDENTE" in CFG  # reapontado p/ engrenagem, lote aprovado 04/12
