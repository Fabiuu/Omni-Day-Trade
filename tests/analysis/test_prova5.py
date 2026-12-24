"""Testes do classificador da prova do item 5 (analise pura).

Fixtures sinteticas com epochs relativos; sem rede, sem motor, sem
relogio real e sem nenhum dado de campo.
"""
import json

from analysis import prova5, prova29

INICIO = 1767225600  # epoch sintetico alinhado a borda M15
FIM = INICIO + 24 * 3600


def _bordas_ok(inicio=INICIO, fim=FIM, excecoes=None):
    """Todas as bordas ok, salvo excecoes {epoch: [status]}."""
    bordas = {b: ["settled"]
              for b in prova29.bordas_esperadas(inicio, fim)}
    for epoch, status in (excecoes or {}).items():
        if status is None:
            bordas.pop(epoch, None)
        else:
            bordas[epoch] = status
    return bordas


def test_24h_limpa_sem_high_gate_nao_observado():
    rel = prova5.analisa_janela(INICIO, FIM, _bordas_ok())
    assert rel["veredito_item5"] == "PASS"
    assert rel["gate_noticia_high"] == "NAO_OBSERVADO"
    assert rel["bordas"]["esperadas"] == 96
    assert rel["bordas"]["contagem"]["ok"] == 96
    assert rel["motivos_fail"] == []


def test_gap_mercado_fechado_e_pausa_explicados():
    esperadas = prova29.bordas_esperadas(INICIO, FIM)
    fechada, pausada = esperadas[10], esperadas[20]
    rel = prova5.analisa_janela(
        INICIO, FIM,
        _bordas_ok(excecoes={fechada: ["market_closed"], pausada: None}),
        pausas=[{"inicio": pausada - 60, "fim": pausada + 60,
                 "motivo": "pausa registrada de teste"}])
    assert rel["veredito_item5"] == "PASS"
    assert rel["bordas"]["contagem"]["mercado_fechado"] == 1
    assert rel["bordas"]["contagem"]["pausa_registrada"] == 1
    assert rel["pausa_total_s"] == 120


def test_borda_perdida_sem_explicacao_reprova():
    esperadas = prova29.bordas_esperadas(INICIO, FIM)
    rel = prova5.analisa_janela(
        INICIO, FIM, _bordas_ok(excecoes={esperadas[30]: None}))
    assert rel["veredito_item5"] == "FAIL"
    assert rel["bordas"]["contagem"]["perdida"] == 1
    assert len(rel["bordas"]["nao_explicados"]) == 1


def test_pausa_sem_motivo_nao_explica_gap():
    esperadas = prova29.bordas_esperadas(INICIO, FIM)
    pausada = esperadas[20]
    rel = prova5.analisa_janela(
        INICIO, FIM, _bordas_ok(excecoes={pausada: None}),
        pausas=[{"inicio": pausada - 60, "fim": pausada + 60,
                 "motivo": "  "}])
    assert rel["veredito_item5"] == "FAIL"
    assert rel["pausas_invalidas"] == 1


def test_high_auditavel_explica_gap_e_prova_gate():
    esperadas = prova29.bordas_esperadas(INICIO, FIM)
    borda = esperadas[40]
    rel = prova5.analisa_janela(
        INICIO, FIM,
        _bordas_ok(excecoes={borda: ["tokei_blocked"]}),
        eventos_high=[{"fonte": "calendario de teste",
                       "evento": "evento forte de teste",
                       "epoch": borda}],
        bloqueios=[{"epoch": borda,
                    "reason_code": "high_impact_news"}])
    assert rel["veredito_item5"] == "PASS"
    assert rel["gate_noticia_high"] == "PROVADO"
    assert rel["bordas"]["contagem"]["noticia_high"] == 1
    assert len(rel["bloqueios_dentro_high"]) == 1
    assert rel["bloqueios_fora_high"] == []


def test_high_sem_fonte_nao_e_auditavel():
    esperadas = prova29.bordas_esperadas(INICIO, FIM)
    borda = esperadas[40]
    rel = prova5.analisa_janela(
        INICIO, FIM,
        _bordas_ok(excecoes={borda: ["tokei_blocked"]}),
        eventos_high=[{"fonte": "", "evento": "evento sem fonte",
                       "epoch": borda}],
        bloqueios=[{"epoch": borda,
                    "reason_code": "high_impact_news"}])
    assert rel["veredito_item5"] == "FAIL"
    assert rel["gate_noticia_high"] == "NAO_PROVADO"
    assert rel["eventos_high_invalidos"] == 1
    assert len(rel["bloqueios_fora_high"]) == 1


def test_bloqueio_fora_de_high_reprova_mesmo_com_bordas_ok():
    rel = prova5.analisa_janela(
        INICIO, FIM, _bordas_ok(),
        bloqueios=[{"epoch": INICIO + 3600,
                    "reason_code": "calendar_unknown"}])
    assert rel["veredito_item5"] == "FAIL"
    assert rel["gate_noticia_high"] == "NAO_PROVADO"


def test_high_presente_sem_bloqueio_gate_nao_observado():
    rel = prova5.analisa_janela(
        INICIO, FIM, _bordas_ok(),
        eventos_high=[{"fonte": "calendario de teste",
                       "evento": "evento forte de teste",
                       "epoch": INICIO + 7200}])
    assert rel["veredito_item5"] == "PASS"
    assert rel["gate_noticia_high"] == "NAO_OBSERVADO"


def test_janela_menor_que_24h_reprova():
    fim = INICIO + 12 * 3600
    rel = prova5.analisa_janela(INICIO, fim, _bordas_ok(INICIO, fim))
    assert rel["veredito_item5"] == "FAIL"


def test_bloqueio_manual_review_nao_e_gap_explicado():
    esperadas = prova29.bordas_esperadas(INICIO, FIM)
    rel = prova5.analisa_janela(
        INICIO, FIM,
        _bordas_ok(excecoes={esperadas[50]: ["manual_review_unknown"]}))
    assert rel["veredito_item5"] == "FAIL"
    assert rel["bordas"]["contagem"]["bloqueado_manual_review"] == 1


def test_cli_json_chaves_str_e_relatorio(tmp_path, capsys):
    entrada = {
        "inicio": INICIO, "fim": FIM,
        "bordas": {str(b): ["no_signal_documented"]
                   for b in prova29.bordas_esperadas(INICIO, FIM)},
    }
    caminho = tmp_path / "entrada.json"
    caminho.write_text(json.dumps(entrada), encoding="utf-8")
    assert prova5.main([str(caminho)]) == 0
    saida = capsys.readouterr().out
    assert "Veredito item 5: PASS" in saida
    assert "Gate noticia High: NAO_OBSERVADO" in saida
    assert prova5.main([str(tmp_path / "ausente.json")]) == 2
