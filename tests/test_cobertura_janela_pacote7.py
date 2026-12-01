import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
SRC = (RAIZ / 'scripts' / 'aceite_1_live_demo.py').read_text(encoding='utf-8')


def test_cobertura_so_com_flag_e_so_log():
    i = SRC.index("if os.environ.get('ODT_COBERTURA_JANELA') == '1':")
    bloco = SRC[i:i + 600]
    assert "gate_reason='cobertura_janela'" in bloco
    assert 'approved=False' in bloco
    assert 'cob_elegiveis=len(_fila_borda)' in bloco
    assert 'cob_despachadas=1 if traded else 0' in bloco
    # antes do retorno do pipeline: nao muda o fluxo
    assert SRC.index('cobertura_janela') < SRC.index(
        'if _rc_pipe is not None:  # saida do smoke sobe direto')


def test_campos_na_allowlist_do_cycle_log():
    for k in ("'cob_borda_epoch'", "'cob_elegiveis'", "'cob_despachadas'",
              "'cob_pipe_cancelado'"):
        assert SRC.count(k) >= 1
    assert "ODT_COBERTURA_JANELA" in SRC
