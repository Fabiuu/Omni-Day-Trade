"""v22x37zz28h: sonda nao dispara em sessao fechada (opt-in, fakes)."""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from tests.test_v22x37zz28_rodizio_laco import _roda, _Feed, _Sess


class _SessFech(_Sess):
    def __init__(self, abre_apos=None):
        super().__init__()
        self.abre_apos = abre_apos
        self.consultas = 0

    def socket_aberto(self):
        self.consultas += 1
        return self.abre_apos is not None and self.consultas > self.abre_apos


def test_sessao_fechada_nao_chama_proposal_nem_conta_erro(monkeypatch):
    monkeypatch.setenv('ODT_SONDA_GUARDA_SESSAO', '1')
    s = _SessFech()
    logs = _roda(s, {'A': _Feed()}, 900 * 100 + 20, [200])
    assert s.calls == []
    g = [l.get('gate_reason') for l in logs]
    assert g.count('sonda_rodizio_sessao_fechada') <= 4
    assert g.count('sonda_rodizio_sessao_fechada') >= 1
    assert 'sonda_rodizio_erro' not in g


def test_reabre_e_retoma(monkeypatch):
    monkeypatch.setenv('ODT_SONDA_GUARDA_SESSAO', '1')
    s = _SessFech(abre_apos=10)
    logs = _roda(s, {'A': _Feed()}, 900 * 100 + 20, [100])
    assert s.calls
    assert all(l.get('gate_reason') != 'sonda_rodizio_erro' for l in logs)


def test_sem_flag_legado_chama_proposal(monkeypatch):
    monkeypatch.delenv('ODT_SONDA_GUARDA_SESSAO', raising=False)
    s = _SessFech()
    _roda(s, {'A': _Feed()}, 900 * 100 + 20, [100])
    assert s.calls


def test_sem_socket_aberto_segue_legado(monkeypatch):
    monkeypatch.setenv('ODT_SONDA_GUARDA_SESSAO', '1')
    s = _Sess()
    _roda(s, {'A': _Feed()}, 900 * 100 + 20, [100])
    assert s.calls
