import re
from pathlib import Path

from scripts.aceite_1_live_demo import (_borda_encerra_e8_ativa,
                                        _borda_passou_do_teto)

SRC = (Path(__file__).resolve().parents[1] / 'scripts' / 'aceite_1_live_demo.py'
       ).read_text(encoding='utf-8')


def test_flag_off_por_padrao_e_on_so_com_1():
    assert _borda_encerra_e8_ativa({}) is False
    assert _borda_encerra_e8_ativa({'ODT_BORDA_ENCERRA_E8': '0'}) is False
    assert _borda_encerra_e8_ativa({'ODT_BORDA_ENCERRA_E8': '1'}) is True


def test_passou_do_teto_no_e8_e_no_e12():
    entry = 1796013000.0
    assert _borda_passou_do_teto(entry, entry - 9, 8) is False
    assert _borda_passou_do_teto(entry, entry - 8, 8) is True
    assert _borda_passou_do_teto(entry, entry, 8) is True
    assert _borda_passou_do_teto(entry, entry - 11, 12) is True


def test_as_duas_guardas_do_loop_dependem_da_flag_e_marcam_a_borda():
    # 1) pre-coleta nao abre com a borda alem do teto
    i = SRC.index('sem prazo: nao abre coleta de 0,25 s')
    ctx = SRC[i - 400:i]
    assert '_borda_encerra_e8_ativa()' in ctx and '_borda_passou_do_teto' in ctx
    # 2) a borda sem desfecho vira 'borda_encerrada_e8' e entra em _entries_puladas
    j = SRC.index("gate_reason='borda_encerrada_e8'")
    bloco = SRC[j - 700:j + 300]
    assert '_borda_encerra_e8_ativa()' in bloco
    assert '_entries_puladas.add(entry_s)' in bloco


def test_legado_do_teto_025_continua_igual():
    # Bug 25+29: teto da pre-coleta e o menor entre o deadline de
    # coleta e E-8s (piso 0,25 preservado). Borda-40 (multi+universo):
    # deadline ancorado no inicio do episodio (T+28s); legado
    # (rollback serial): DEADLINE_CICLO_S como antes.
    assert len(re.findall(
        r"_teto = max\(0\.25, min\(\s+"
        r"\(ciclo_t0 \+ DEADLINE_COLETA_BORDA_S\s+"
        r"- monotonic\(\) if _borda40_ativo\s+"
        r"else DEADLINE_CICLO_S\),\s+"
        r"entry_s - 8 - utc_borda\(\)\)\)", SRC)) == 1


def test_contador_e_fases_no_log_de_borda_encerrada():
    j = SRC.index("gate_reason='borda_encerrada_e8'")
    bloco = SRC[j - 300:j + 900]
    for chave in ('bordas_encerradas_teto', 'reentradas', 'restam_s',
                  'desde_janela_s', 'fases='):
        assert chave in bloco
    assert "_borda_stats['encerradas_teto'] += 1" in SRC
