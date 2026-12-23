"""Bug 32: quorum 5 direcionais como regra unica, sem opt-in."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.agents.directional_contract import AGENT_IDS
from test_forex_directional_selection import forex
from test_directional_selection import record

FILTROS = ('analyst_volatility', 'entry_timer', 'analyst_context_score')
VOTANTES = [a for a in AGENT_IDS if a not in FILTROS]


def _caso(n_call, n_put=0):
    v = VOTANTES[:n_call + n_put]
    ent = {}
    for i, a in enumerate(v):
        ent[a] = record('CALL' if i < n_call else 'PUT', confidence=1)
    return forex(ent)


def test_padrao_regra_anterior_5_votos_nao_basta(monkeypatch):
    # Bug 32: sem flag, 5 direcionais bastam e 4 nao bastam.
    monkeypatch.delenv('ODT_QUORUM_5DE8', raising=False)
    assert _caso(5).result == 'CALL'
    assert _caso(4).result == 'NO_TRADE_QUORUM'


def test_5_votos_direcionais_bastam_com_flag(monkeypatch):
    monkeypatch.setenv('ODT_QUORUM_5DE8', '1')
    assert _caso(5).result == 'CALL'


def test_4_votos_nao_bastam_com_flag(monkeypatch):
    monkeypatch.setenv('ODT_QUORUM_5DE8', '1')
    assert _caso(4).result == 'NO_TRADE_QUORUM'


def test_zero_voto_nao_compra(monkeypatch):
    monkeypatch.setenv('ODT_QUORUM_5DE8', '1')
    assert forex({}).result == 'NO_TRADE_QUORUM'


def test_empate_e_maioria_com_flag(monkeypatch):
    monkeypatch.setenv('ODT_QUORUM_5DE8', '1')
    assert _caso(3, 3).result == 'NO_TRADE_TIE'
    assert _caso(3, 2).result == 'CALL'
    assert _caso(4, 1).result == 'CALL'


def test_filtros_sozinhos_nao_formam_quorum(monkeypatch):
    monkeypatch.setenv('ODT_QUORUM_5DE8', '1')
    ent = {a: record('CALL', confidence=1) for a in FILTROS}
    assert forex(ent).result == 'NO_TRADE_QUORUM'
