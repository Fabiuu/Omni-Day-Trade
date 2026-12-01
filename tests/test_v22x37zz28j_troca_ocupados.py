"""v22x37zz28j: troca de par por payout nao escolhe par ocupado."""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import scripts.aceite_1_live_demo as m

C = [dict(symbol='frxAUDCAD', feed_ok=True, payout=1.86),
     dict(symbol='frxGBPCAD', feed_ok=True, payout=1.89),
     dict(symbol='frxEURCAD', feed_ok=True, payout=1.84)]


def test_legado_pega_o_primeiro_mesmo_ocupado():
    assert m._escolhe_par_troca(C, 'frxNZDUSD', 1.75) == 'frxAUDCAD'


def test_ocupado_e_pulado():
    assert m._escolhe_par_troca(
        C, 'frxNZDUSD', 1.75, {'frxAUDCAD'}) == 'frxGBPCAD'


def test_todos_ocupados_devolve_none():
    assert m._escolhe_par_troca(
        C, 'frxNZDUSD', 1.75,
        {'frxAUDCAD', 'frxGBPCAD', 'frxEURCAD'}) is None


def test_piso_feed_e_par_atual_continuam():
    c = [dict(symbol='A', feed_ok=False, payout=1.9),
         dict(symbol='B', feed_ok=True, payout=1.5),
         dict(symbol='X', feed_ok=True, payout=1.9),
         dict(symbol='D', feed_ok=True, payout=None),
         dict(symbol='E', feed_ok=True, payout=1.8)]
    assert m._escolhe_par_troca(c, 'X', 1.75, set()) == 'E'


def test_runner_le_a_flag_e_launcher_injeta():
    src = open(m.__file__, encoding='utf-8').read()
    assert "ODT_PAR_TROCA_EXCLUI_OCUPADOS" in src
    assert "_escolhe_par_troca(" in src
    import scripts.launcher_demo_continuo as L
    assert "ODT_PAR_TROCA_EXCLUI_OCUPADOS" in open(
        L.__file__, encoding='utf-8').read()
