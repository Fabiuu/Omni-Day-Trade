"""Guard minimo de corte no dispatch da compra (opt-in por env
ODT_CORTE_DISPATCH_EPOCH). Relogio falso: corte 01:00:00, compra a
00:59:59 passa e a 01:00:00 bloqueia (>=), no runner e no launcher."""
import re
from datetime import datetime, timedelta, timezone

from scripts import aceite_1_live_demo as R
from scripts.launcher_demo_continuo import resolve_corte
from tests.test_launcher_demo_continuo import Relogio, SpawnFalso, _cfg, _loop

TZ = timezone(timedelta(hours=-3))
CORTE = datetime(2026, 11, 30, 1, 0, 0, tzinfo=TZ).timestamp()
ISO = '2026-11-30T01:00:00-03:00'


def test_runner_borda_00_59_59_passa_e_01_00_00_bloqueia():
    corte = R._corte_dispatch_epoch({'ODT_CORTE_DISPATCH_EPOCH':
                                     str(int(CORTE))})
    assert corte == CORTE
    assert R._corte_dispatch_passou(CORTE - 1, corte) is False
    assert R._corte_dispatch_passou(CORTE, corte) is True
    assert R._corte_dispatch_passou(CORTE + 1, corte) is True


def test_runner_sem_env_e_identico():
    assert R._corte_dispatch_epoch({}) is None
    assert R._corte_dispatch_epoch({'ODT_CORTE_DISPATCH_EPOCH': ''}) is None
    assert R._corte_dispatch_passou(9e12, None) is False


def test_runner_env_invalida_falha_fechada():
    for bad in ('x', 'nan', 'inf'):
        c = R._corte_dispatch_epoch({'ODT_CORTE_DISPATCH_EPOCH': bad})
        assert c == -1.0
        assert R._corte_dispatch_passou(1.0, c) is True


def test_guard_esta_antes_do_unico_dispatch_once():
    src = open(R.__file__, encoding='utf-8').read()
    assert src.count('await kernel.dispatch_once()') == 1
    i_guard = src.index('_corte_dispatch_passou(\n')
    i_disp = src.index('await kernel.dispatch_once()')
    assert i_guard < i_disp
    assert i_disp - i_guard < 3000  # logo antes, sem pipeline no meio
    assert "gate_reason='corte_dispatch'" in src


def test_launcher_gate_borda_no_corte_nao_spawna_e_antes_spawna(tmp_path):
    assert resolve_corte(0.0, None, ISO) == CORTE
    alvo = (int((CORTE - 3000) // 900) + 1) * 900
    # corte exatamente na borda alvo: bloqueia (>=)
    cfg = _cfg(tmp_path, deadline_abs_epoch=float(alvo))
    rel = Relogio(alvo - 800.0)
    sp = SpawnFalso(rel)
    d, _ = _loop(cfg, rel, sp)
    assert d == 'corte_variante' and sp.chamadas == []
    # corte na borda seguinte: a borda alvo spawna, a seguinte (== corte)
    # e bloqueada
    cfg2 = _cfg(tmp_path, deadline_abs_epoch=float(alvo) + 900)
    rel2 = Relogio(alvo - 800.0)
    sp2 = SpawnFalso(rel2)
    d2, _ = _loop(cfg2, rel2, sp2)
    assert d2 == 'corte_variante'
    assert [b for b, _ in sp2.chamadas] == [alvo]
