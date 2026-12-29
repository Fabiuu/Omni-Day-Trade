"""Testes do amostrador de campo (itens 5, 29 e 31).

Sem rede, sem processo real e sem dado de campo: payloads sinteticos
e funcoes injetadas. O caso central e a colisao de papel que gerou
falso duplicado na janela do item 5.
"""
import json

from analysis import amostrador_campo as ac


def test_papel_relay_nao_vira_motor():
    cmd = r"python.exe app\scripts\relay_demo_continuo.py"
    assert ac.classifica_papel(cmd) == "relay"


def test_papel_runner_nao_vira_painel():
    cmd = (r"python.exe app\scripts\aceite_1_live_demo.py "
           r"--persist-panel-json work\painel-ciclos.json")
    assert ac.classifica_papel(cmd) == "runner"


def test_papel_demais_regras_e_outro():
    casos = {
        r"python.exe app\scripts\launcher_demo_continuo.py": "motor",
        r"python.exe -m engine.stop_server": "stop_server",
        r"python.exe app\scripts\news_runtime_service.py": "news",
        r"python.exe -m engine.api.painel_readonly_main": "painel",
        r"powershell -File iniciar-painel.ps1": "painel",
        r"python.exe app\scripts\gerar_evidencia_dry.py": "evidencia",
        r"python.exe qualquer_coisa.py": "outro",
        "": "outro",
        None: "outro",
    }
    for cmd, papel in casos.items():
        assert ac.classifica_papel(cmd) == papel, cmd


def test_amostra_whitelist_nao_copia_identificador():
    relay = {
        "estado_robo": "operando", "real_ativo": False,
        "conta_demo_autenticada": True, "conta": "NAO-COPIAR",
        "loginid": "NAO-COPIAR", "token": "NAO-COPIAR",
        "decisoes": [{"ts": 10, "quorum": True,
                      "contract_id": "NAO-COPIAR"}],
        "agentes": ["a", "b"],
        "tokei": {"status": "ok", "reason_code": None,
                  "block_new_entries": False},
    }
    continuo = {"live": True, "status": "ok", "symbol": "frxEURUSD"}
    procs = [{"pid": 1, "ppid": 0, "criado": "x",
              "linha_comando": r"python relay_demo_continuo.py segredo"}]
    amostra = ac.monta_amostra(relay, continuo, 200, procs, 1000.0)
    texto = json.dumps(amostra)
    assert "NAO-COPIAR" not in texto
    assert "segredo" not in texto
    assert amostra["health_http"] == 200
    assert amostra["real_ativo"] is False
    assert amostra["agentes_n"] == 2
    assert amostra["decisoes_n"] == 1
    assert amostra["procs"] == [
        {"pid": 1, "ppid": 0, "papel": "relay", "criado": "x",
         "ram_mb": None, "cpu_s": None, "cpu_pct": None}]
    assert amostra["ram_mb"] is None
    assert amostra["cpu_omni_pct"] is None


def test_amostra_entrada_invalida_nao_quebra():
    amostra = ac.monta_amostra(None, "lixo", None, None, 1000.0)
    assert amostra["decisoes_n"] == 0
    assert amostra["agentes_n"] is None
    assert amostra["procs"] == []


def test_resumo_agrega_e_conta_papeis():
    rows = [
        {"epoch": 0, "health_http": 200, "continuo_live": True,
         "conta_demo_autenticada": True, "real_ativo": False,
         "ram_mb": 100.0,
         "procs": [{"pid": 1, "papel": "motor"},
                   {"pid": 2, "papel": "relay"}]},
        {"epoch": 600, "health_http": 200, "continuo_live": False,
         "conta_demo_autenticada": True, "real_ativo": False,
         "ram_mb": 300.0,
         "procs": [{"pid": 1, "papel": "motor"},
                   {"pid": 2, "papel": "relay"}]},
        {"epoch": 1200, "health_http": None, "ram_mb": 200.0,
         "procs": [{"pid": 3, "papel": "motor"}]},
        "linha-invalida",
    ]
    resumo = ac.resumo_amostras(rows)
    assert resumo["amostras"] == 3
    assert resumo["duracao_min"] == 20.0
    assert resumo["ram_mb"]["media"] == 200.0
    assert resumo["ram_mb"]["pico"] == 300.0
    assert resumo["health_200"] == 2
    assert resumo["continuo_live"] == 1
    assert resumo["demo_autenticada"] == 2
    assert resumo["real_ativo"] == 0
    assert resumo["conjuntos_processo"] == 2
    assert resumo["pids_por_papel"] == {"motor": 2, "relay": 1}


def test_resumo_vazio():
    assert ac.resumo_amostras([]) == {"amostras": 0}
    assert ac.resumo_amostras(None) == {"amostras": 0}


def test_coleta_com_fontes_injetadas():
    def buscar(base, caminho, timeout_s=10):
        if caminho == "/health":
            return 200, {}
        if "relay" in caminho:
            return 200, {"real_ativo": False,
                         "conta_demo_autenticada": True}
        return 200, {"live": True}

    amostra = ac.coleta("http://local", None, buscar=buscar,
                        listar_processos=lambda app_dir: [],
                        agora=lambda: 1000.0)
    assert amostra["health_http"] == 200
    assert amostra["continuo_live"] is True
    assert amostra["epoch"] == 1000.0


def test_roda_respeita_duracao_e_grava_jsonl(tmp_path):
    relogio = {"t": 0.0}

    def agora():
        return relogio["t"]

    def dormir(s):
        relogio["t"] += s

    def coletar(base, app_dir):
        return {"epoch": relogio["t"]}

    saida = tmp_path / "amostras.jsonl"
    gravadas = ac.roda("http://local", None, str(saida), 60.0, 120.0,
                       coletar=coletar, dormir=dormir, agora=agora)
    linhas = saida.read_text(encoding="utf-8").strip().splitlines()
    assert gravadas == 3
    assert [json.loads(ln)["epoch"] for ln in linhas] == [0.0, 60.0, 120.0]


def test_main_resumir(tmp_path, capsys):
    arq = tmp_path / "amostras.jsonl"
    arq.write_text(
        json.dumps({"epoch": 0, "health_http": 200}) + "\nlixo\n",
        encoding="utf-8")
    assert ac.main(["--resumir", str(arq)]) == 0
    resumo = json.loads(capsys.readouterr().out)
    assert resumo["amostras"] == 1
    assert resumo["health_200"] == 1


def test_amostra_ram_cpu_por_processo_e_agregados():
    procs = [
        {"pid": 1, "ppid": 0, "papel": "painel", "criado": "x",
         "ram_mb": 89.5, "cpu_s": 10.0, "cpu_pct": 0.5},
        {"pid": 2, "ppid": 0, "papel": "motor", "criado": "x",
         "ram_mb": 20.0, "cpu_s": 5.0, "cpu_pct": 1.5},
    ]
    amostra = ac.monta_amostra({}, {}, 200, procs, 1000.0)
    assert amostra["ram_mb"] == 109.5
    assert amostra["cpu_omni_pct"] == 2.0
    assert amostra["procs"][0]["ram_mb"] == 89.5


def test_cpu_pct_delta_e_primeira_amostra_none():
    anterior = {}
    p1 = [{"pid": 1, "cpu_s": 10.0}]
    assert ac.enriquece_cpu_pct(p1, 100.0, anterior)[0].get(
        "cpu_pct") is None
    p2 = [{"pid": 1, "cpu_s": 10.6}]
    assert ac.enriquece_cpu_pct(p2, 160.0, anterior)[0][
        "cpu_pct"] == 1.0


def test_resumo_ram_cpu_por_papel():
    rows = [
        {"epoch": 0, "procs": [{"pid": 1, "papel": "painel",
                                "ram_mb": 80.0, "cpu_pct": 0.1}]},
        {"epoch": 60, "procs": [{"pid": 1, "papel": "painel",
                                 "ram_mb": 100.0, "cpu_pct": 0.3}]},
    ]
    resumo = ac.resumo_amostras(rows)
    painel = resumo["ram_cpu_por_papel"]["painel"]
    assert painel["ram_mb"] == {"media": 90.0, "pico": 100.0,
                                "min": 80.0, "n": 2}
    assert painel["cpu_pct"]["media"] == 0.2
