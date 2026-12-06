"""Testes do harness da prova do item 29 (analise pura). So leitura de
fixtures sinteticas em tmp_path; sem rede, sem motor, sem relogio real.
"""
from datetime import datetime, timezone

from analysis import prova29

PID = 4242
COMMIT12 = "abcdef123456"


def _epoch(iso):
    return int(datetime.fromisoformat(iso).replace(
        tzinfo=timezone.utc).timestamp())


# Domingo 2026-12-06 21:00 BRT = segunda 2026-12-07 00:00 UTC.
INICIO = _epoch("2026-12-07T00:00:00+00:00")


def _constroi_work_root(raiz, inicio, fim, *, bordas_ok=None,
                        bordas_fechadas=(), bordas_faltando=(),
                        reconexoes=1, incl_ram=0.0, halt=False,
                        diverge=False, pid=PID):
    """work_root sintetico para analisa_prova. Retorna o Path."""
    import json
    from pathlib import Path
    raiz = Path(raiz)
    (raiz / "episodios").mkdir(parents=True, exist_ok=True)
    bordas = prova29.bordas_esperadas(inicio, fim)
    if bordas_ok is None:
        bordas_ok = list(bordas)
    linhas_jsonl = []
    for i, borda in enumerate(bordas):
        linhas_jsonl.append({
            "evento": "runner_commit_episodio", "episodio": i + 1,
            "declarado": COMMIT12, "atual": COMMIT12,
            "diverge": bool(diverge), "pid": pid, "ts": borda - 100.0})
        linhas_jsonl.append({
            "evento": "saida_rc_contagem", "episodio": i + 1,
            "returncode": 8,
            "contagem_rc": {"8": i + 1}, "resumo": "rc8=%d" % (i + 1),
            "pid": pid, "ts": borda + 100.0})
        if borda in bordas_faltando:
            continue
        status = ("market_closed" if borda in bordas_fechadas
                  else "settled" if borda in bordas_ok
                  else "no_signal_documented")
        (raiz / "episodios" / ("ep-%d-a1.stdout.txt" % borda)).write_text(
            '{"orders_sent": 0, "refusals": {"total": 0}, '
            '"status": "%s"}\n' % status, encoding="utf-8")
        (raiz / "episodios" / ("ep-%d-a1.stderr.txt" % borda)).write_text(
            '{"market_probe": {"resultado": "%s", "utc_epoch": %d}}\n'
            % ("closed" if status == "market_closed" else "open", borda),
            encoding="utf-8")
    if halt:
        linhas_jsonl.append({"evento": "halt", "motivo": "teste_halt",
                            "ts": fim - 10.0})
        (raiz / "HALT_SISTEMA").write_text(
            '{"motivo": "teste_halt", "ts": %d}' % (fim - 10),
            encoding="utf-8")
    (raiz / "launcher-continuo.jsonl").write_text(
        "".join(json.dumps(e, sort_keys=True) + "\n" for e in linhas_jsonl),
        encoding="utf-8")
    (raiz / "launcher-continuo-estado.json").write_text(
        '{"ultimo_terminal": %d}' % bordas[-1], encoding="utf-8")
    probes = []
    for i in range(reconexoes):
        probes.append({"type": "TOKEN_PROBE", "run_id": "ep-teste",
                       "pid": pid, "probe_epoch": inicio + 3600 * (i + 1),
                       "result": "reconectado"})
    probes.append({"type": "TOKEN_PROBE", "run_id": "ep-teste",
                   "pid": pid, "probe_epoch": inicio + 1800,
                   "result": "ok"})
    (raiz / "token-probe.jsonl").write_text(
        "".join(json.dumps(p, sort_keys=True) + "\n" for p in probes),
        encoding="utf-8")
    linhas_csv = ["ts_epoch,pid,ws_mb"]
    for borda in bordas:
        linhas_csv.append("%d,%d,%.1f" % (borda, pid + borda, 200.0))
    (raiz / "runner-ram-metrics.csv").write_text(
        "\n".join(linhas_csv) + "\n", encoding="utf-8")
    amostras = []
    t = inicio
    while t <= fim:
        amostras.append((t, 100.0 + incl_ram * (t - inicio) / 3600.0))
        t += 600
    return raiz, amostras


def _analisa(raiz, inicio, fim, amostras, **kw):
    kw.setdefault("launcher_pid", PID)
    return prova29.analisa_prova(raiz, inicio, fim,
                                 amostras_ram_launcher=amostras, **kw)


def test_parse_linha_stderr():
    assert prova29.parse_linha_stderr(
        '{"market_probe": {"resultado": "open", "utc_epoch": 1}}') == (
        "market_probe", {"resultado": "open", "utc_epoch": 1})
    assert prova29.parse_linha_stderr(
        '{"mercado_fechado_decisao": {"decisao": "erro"}}') == (
        "mercado_fechado_decisao", {"decisao": "erro"})
    assert prova29.parse_linha_stderr("texto livre") is None
    assert prova29.parse_linha_stderr('{"outra": 1}') is None
    assert prova29.parse_linha_stderr("{invalido") is None
    assert prova29.parse_linha_stderr("[1, 2]") is None


def test_status_final_stdout():
    assert prova29.status_final_stdout(
        '{"status": "settled"}\n{"status": "no_signal_documented"}\n'
    ) == "no_signal_documented"
    assert prova29.status_final_stdout("nada aqui\n") is None
    assert prova29.status_final_stdout('{"orders_sent": 0}\n') is None
    assert prova29.status_final_stdout(
        "lixo\n{\"status\": \"market_closed\"}\n") == "market_closed"


def test_ler_jsonl():
    import pathlib
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        caminho = pathlib.Path(tmp) / "a.jsonl"
        caminho.write_text('{"a": 1}\nruim\n{"b": 2}\n\n',
                           encoding="utf-8")
        eventos, ruins, existe = prova29.ler_jsonl(caminho)
        assert eventos == [{"a": 1}, {"b": 2}]
        assert ruins == 1
        assert existe is True
        assert prova29.ler_jsonl(pathlib.Path(tmp) / "falta.jsonl") == (
            [], 0, False)


def test_bordas_esperadas():
    assert prova29.bordas_esperadas(1000, 1000 + 900) == [1800]
    assert prova29.bordas_esperadas(900, 1800) == [1800]
    assert prova29.bordas_esperadas(901, 1800) == [1800]
    assert prova29.bordas_esperadas(0, 2700) == [900, 1800, 2700]


def test_classifica_borda():
    fim = 10000
    assert prova29.classifica_borda(900, ["settled"], fim) == "ok"
    assert prova29.classifica_borda(
        900, ["no_signal_documented"], fim) == "ok"
    assert prova29.classifica_borda(900, ["market_closed"], fim) == (
        "mercado_fechado")
    assert prova29.classifica_borda(
        900, ["manual_review_unknown"], fim) == "bloqueado_manual_review"
    assert prova29.classifica_borda(900, [], fim) == "perdida"
    assert prova29.classifica_borda(900, [], 800) == "pendente"
    assert prova29.classifica_borda(900, ["feed_unavailable"], 10000) == (
        "perdida")
    assert prova29.classifica_borda(900, ["feed_unavailable"], 2000) == (
        "incompleto")


def test_inclinacao_mb_h():
    assert prova29.inclinacao_mb_h([(0, 100.0), (3600, 100.0)]) == 0.0
    assert abs(prova29.inclinacao_mb_h(
        [(0, 100.0), (3600, 110.0)]) - 10.0) < 1e-9
    assert abs(prova29.inclinacao_mb_h(
        [(0, 100.0), (3600, 90.0)]) + 10.0) < 1e-9
    assert prova29.inclinacao_mb_h([(0, 100.0)]) is None
    assert prova29.inclinacao_mb_h([]) is None
    assert prova29.inclinacao_mb_h([(5, 1.0), (5, 2.0)]) is None


def test_cruzou_00utc():
    inicio = INICIO
    fim = inicio + 7 * 3600
    ok, motivo, meias = prova29.cruzou_00utc(inicio, fim)
    assert ok is True
    assert meias == [inicio]
    ok, _motivo, _meias = prova29.cruzou_00utc(inicio + 600, fim)
    assert ok is True  # inicio na virada (tolerancia 15 min)
    ok, _motivo, _meias = prova29.cruzou_00utc(inicio + 3600, fim)
    assert ok is False  # 1 h apos a virada, sem virada na janela
    ok, _motivo, meias = prova29.cruzou_00utc(
        inicio + 3600, inicio + 30 * 3600)
    assert ok is True
    assert meias == [inicio + 86400]


def test_analisa_pass(tmp_path):
    fim = INICIO + 7 * 3600
    raiz, amostras = _constroi_work_root(tmp_path, INICIO, fim)
    rel = _analisa(raiz, INICIO, fim, amostras)
    assert rel["veredito"] == "PASS", rel["motivos_fail"]
    assert rel["bordas"]["esperadas"] == 28
    assert rel["bordas"]["ok"] == 28
    assert rel["reconexoes"]["total"] == 1
    assert rel["criterios"]["mesmo_pid"]["ok"] is True
    assert rel["criterios"]["ram_plana"]["ok"] is True
    assert rel["criterios"]["cruzou_00utc"]["ok"] is True
    assert rel["launcher"]["runner_commit_declarado"] == COMMIT12
    assert rel["launcher"]["diverge"] is False
    texto = prova29.relatorio_markdown(rel)
    assert "Veredito: PASS" in texto


def test_analisa_mercado_fechado_nao_e_perda(tmp_path):
    fim = INICIO + 7 * 3600
    bordas = prova29.bordas_esperadas(INICIO, fim)
    raiz, amostras = _constroi_work_root(
        tmp_path, INICIO, fim, bordas_fechadas={bordas[0], bordas[1]})
    rel = _analisa(raiz, INICIO, fim, amostras)
    assert rel["veredito"] == "PASS", rel["motivos_fail"]
    assert rel["bordas"]["mercado_fechado"] == 2
    assert rel["bordas"]["ok"] == 26


def test_analisa_borda_perdida_falha(tmp_path):
    fim = INICIO + 7 * 3600
    bordas = prova29.bordas_esperadas(INICIO, fim)
    raiz, amostras = _constroi_work_root(
        tmp_path, INICIO, fim, bordas_faltando={bordas[5]})
    rel = _analisa(raiz, INICIO, fim, amostras)
    assert rel["veredito"] == "FAIL"
    assert rel["criterios"]["zero_bordas_perdidas"]["ok"] is False
    assert rel["bordas"]["perdida"] == 1


def test_analisa_ram_subindo_falha(tmp_path):
    fim = INICIO + 7 * 3600
    raiz, amostras = _constroi_work_root(
        tmp_path, INICIO, fim, incl_ram=10.0)
    rel = _analisa(raiz, INICIO, fim, amostras)
    assert rel["veredito"] == "FAIL"
    assert rel["criterios"]["ram_plana"]["ok"] is False
    assert rel["ram"]["launcher"]["inclinacao_mb_h"] is not None
    assert rel["ram"]["launcher"]["inclinacao_mb_h"] > 5.0


def test_analisa_sem_reconexao_falha(tmp_path):
    fim = INICIO + 7 * 3600
    raiz, amostras = _constroi_work_root(
        tmp_path, INICIO, fim, reconexoes=0)
    rel = _analisa(raiz, INICIO, fim, amostras)
    assert rel["veredito"] == "FAIL"
    assert rel["criterios"]["reconexao"]["ok"] is False


def test_analisa_sem_virada_falha(tmp_path):
    inicio = INICIO + 3600
    fim = inicio + 5 * 3600
    raiz, amostras = _constroi_work_root(tmp_path, inicio, fim)
    rel = _analisa(raiz, inicio, fim, amostras)
    assert rel["veredito"] == "FAIL"
    assert rel["criterios"]["cruzou_00utc"]["ok"] is False


def test_analisa_halt_falha(tmp_path):
    fim = INICIO + 7 * 3600
    raiz, amostras = _constroi_work_root(tmp_path, INICIO, fim, halt=True)
    rel = _analisa(raiz, INICIO, fim, amostras)
    assert rel["veredito"] == "FAIL"
    assert any("halt" in m for m in rel["motivos_fail"])


def test_analisa_diverge_falha(tmp_path):
    fim = INICIO + 7 * 3600
    raiz, amostras = _constroi_work_root(
        tmp_path, INICIO, fim, diverge=True)
    rel = _analisa(raiz, INICIO, fim, amostras)
    assert rel["veredito"] == "FAIL"
    assert rel["criterios"]["mesmo_pid"]["ok"] is False


def test_analisa_launcher_morreu_falha(tmp_path):
    fim = INICIO + 7 * 3600
    raiz, amostras = _constroi_work_root(tmp_path, INICIO, fim)
    rel = _analisa(raiz, INICIO, fim, amostras, launcher_morreu=True)
    assert rel["veredito"] == "FAIL"
    assert rel["criterios"]["mesmo_pid"]["ok"] is False


def test_analisa_sem_episodios_falha(tmp_path):
    import pathlib
    raiz = pathlib.Path(tmp_path)
    (raiz / "episodios").mkdir()
    rel = _analisa(raiz, INICIO, INICIO + 7 * 3600, [])
    assert rel["veredito"] == "FAIL"
    assert any("nenhum episodio" in m for m in rel["motivos_fail"])
