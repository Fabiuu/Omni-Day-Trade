"""Fila da borda: log so na mudanca + heartbeat 60 s
(pedido do usuario 30/11 00:46; so log, sem mudar espera). Local, sem relogio real."""
from pathlib import Path

from scripts import aceite_1_live_demo as m

SRC = (Path(__file__).resolve().parents[1] / 'scripts'
       / 'aceite_1_live_demo.py').read_text()


def test_log_so_na_mudanca_e_heartbeat():
    st = {'chave': None, 'ult': None, 'suprimidas': 0}
    k = (100, 25, ())
    assert m._fila_borda_emitir(st, k, 0.0) == (True, 0)
    for i in range(1, 50):                       # ~5/s por 10 s
        assert m._fila_borda_emitir(st, k, i * 0.2) == (False, 0)
    assert st['suprimidas'] == 49
    # mudanca de estado emite e reporta o que foi suprimido
    assert m._fila_borda_emitir(st, (100, 24, ()), 10.0) == (True, 49)
    # heartbeat apos 60 s sem mudanca
    assert m._fila_borda_emitir(st, (100, 24, ()), 69.9) == (False, 0)
    assert m._fila_borda_emitir(st, (100, 24, ()), 70.1) == (True, 1)
    # nova borda = nova chave
    assert m._fila_borda_emitir(st, (220, 25, ()), 70.2)[0] is True


def test_4225_linhas_em_13_min_viram_poucas():
    st = {'chave': None, 'ult': None, 'suprimidas': 0}
    n = 0
    for i in range(4225):
        t = i * (780.0 / 4225)
        n += m._fila_borda_emitir(st, (100, 25, ()), t)[0]
    assert n <= 14        # 1 + um heartbeat por minuto


def test_ligacoes_sob_flag_e_perfil():
    assert "ODT_FILA_BORDA_RESUMIDA') == '1'" in SRC
    assert "'fila_suprimidas', 'sombra_vetaria')}" in SRC
    L = (Path(__file__).resolve().parents[1] / 'scripts'
         / 'launcher_demo_continuo.py').read_text()
    assert "'ODT_FILA_BORDA_RESUMIDA': '1'" in L


def test_off_mantem_log_sempre():
    i = SRC.index("_fila_emite, _fila_sup = True, 0")
    assert SRC[i:i + 400].count("ODT_FILA_BORDA_RESUMIDA") == 1


def test_espera_da_borda_nao_foi_alterada():
    assert 'ODT_BORDA_PACING' not in SRC
    assert '_borda_pacing_s' not in SRC
