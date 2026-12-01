"""update1 (registro): gate de evidencia do continuo aceita
evidencia de QUALQUER par forex do universo do MESMO commit/pin.

Causa provada no PC (instalacao nova, 13:21 BRT): o launcher comparava o
simbolo do manifesto (frxGBPUSD, par validado no dry) com
cfg.symbols[0] (default frxEURUSD, nunca repassado pelo bootstrap) ->
evidencia_de_outro_simbolo -> HALT_SISTEMA gate_evidencia a cada
episodio. O patch confere o simbolo do PROPRIO manifesto; o checker
segue exigindo par forex conhecido (_FOREX_CHECKER), mesmo
code_hash/pin/zip e reexecucao pos-dry. Nao muda decisao de trade.
"""
import json
from types import SimpleNamespace

import scripts.launcher_demo_continuo as launcher


def _cfg(tmp_path, manifesto=None):
    ev = tmp_path / 'dry-evidence.json'
    if manifesto is not None:
        ev.write_text(json.dumps(manifesto), encoding='utf-8')
    return SimpleNamespace(evidence_path=str(ev), symbols=('frxEURUSD',))


def test_par_forex_do_manifesto_e_o_conferido(tmp_path):
    cfg = _cfg(tmp_path, {'symbol': 'frxGBPUSD'})
    assert launcher._symbol_gate_continuo(cfg) == 'frxGBPUSD'


def test_sintetico_nunca_passa_pelo_atalho(tmp_path):
    # R_100/sintetico: cai no default do perfil e o gate reprova
    cfg = _cfg(tmp_path, {'symbol': 'R_100'})
    assert launcher._symbol_gate_continuo(cfg) == 'frxEURUSD'
    cfg2 = _cfg(tmp_path, {'symbol': '1HZ100V'})
    assert launcher._symbol_gate_continuo(cfg2) == 'frxEURUSD'


def test_manifesto_ausente_ou_ilegivel_cai_no_default(tmp_path):
    assert launcher._symbol_gate_continuo(_cfg(tmp_path)) == 'frxEURUSD'
    ev = tmp_path / 'dry-evidence.json'
    ev.write_text('{lixo', encoding='utf-8')
    assert launcher._symbol_gate_continuo(
        _cfg(tmp_path)) == 'frxEURUSD'


def test_campo_symbol_invalido_cai_no_default(tmp_path):
    cfg = _cfg(tmp_path, {'symbol': 123})
    assert launcher._symbol_gate_continuo(cfg) == 'frxEURUSD'
    cfg2 = _cfg(tmp_path, {'sem': 'symbol'})
    assert launcher._symbol_gate_continuo(cfg2) == 'frxEURUSD'


def test_checker_recebe_o_simbolo_do_gate_continuo():
    src = open(launcher.__file__, encoding='utf-8').read()
    assert 'code_hash, _symbol_gate_continuo(cfg)' in src
    assert 'code_hash, cfg.symbols[0]' not in src
