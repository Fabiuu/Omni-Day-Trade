"""v22x37y: requirements.txt + requirements-aceite1.txt resolvem juntos (instalador)."""
import re
from pathlib import Path

R = Path(__file__).resolve().parents[1]


def _pins(nome):
    out = {}
    for ln in (R / nome).read_text().splitlines():
        m = re.match(r'^([A-Za-z0-9_.\-]+)==([^\s#]+)', ln)
        if m:
            out[m.group(1).lower().replace('_', '-')] = m.group(2)
    return out


def test_pins_em_comum_tem_a_mesma_versao():
    base, ace = _pins('requirements.txt'), _pins('requirements-aceite1.txt')
    diverge = {k: (base[k], ace[k]) for k in set(base) & set(ace) if base[k] != ace[k]}
    assert diverge == {}


def test_ccxt_fora_do_instalador_e_sem_import_no_motor():
    assert 'ccxt' not in _pins('requirements.txt')
    assert 'ccxt' not in _pins('requirements-aceite1.txt')
    for pasta in ('engine', 'scripts'):
        for p in (R / pasta).rglob('*.py'):
            txt = p.read_text(encoding='utf-8', errors='ignore')
            assert not re.search(r'^\s*(import|from)\s+ccxt\b', txt, re.M), p


def test_cffi_do_dry_continua_2_1_1():
    assert _pins('requirements-aceite1.txt')['cffi'] == '2.1.1'
