"""Relogio fake compartilhado pelos harnesses #290."""
import sys
import time
from types import SimpleNamespace

import pytest
from engine.data import deriv_demo_readonly as readonly, saude_fontes


@pytest.fixture(autouse=True)
def estado_relogio_limpo(monkeypatch):
    # Cada cenario comeca sem marcas nem timestamps da execucao anterior.
    # Substitui os dicts em vez de limpar os originais do processo.
    monkeypatch.setattr(saude_fontes, '_MARCAS', {})
    monkeypatch.setattr(saude_fontes, '_ULT_DESCARGA', {})
    monkeypatch.setattr(readonly, '_ENVIOS', {})


class MonotonicRealProibido(BaseException):
    """#290 (ordem do dono): NAO herda de Exception de proposito: um
    except Exception largo ou loop de retry NAO pode engolir o erro do
    poison e tentar de novo."""


class _TimeSemMonotonic:
    """Proxy do modulo time: TUDO delega pro time real, menos monotonic,
    que levanta MonotonicRealProibido. Escopado por modulo de producao
    (o time GLOBAL, usado pelo event loop/websockets/pytest, NAO e
    tocado)."""
    __slots__ = ('_real',)

    def __init__(self, real):
        object.__setattr__(self, '_real', real)

    def monotonic(self):
        raise MonotonicRealProibido(
            'monotonic REAL proibido neste harness (#290)')

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, '_real'), name)


@pytest.fixture
def _sem_monotonic_real(monkeypatch, estado_relogio_limpo):
    """#290 (ordem do dono): dentro DESTE harness, qualquer chamada
    escondida ao monotonic REAL vinda de modulo de producao (engine.* ou
    o runner) quebra o teste alto em vez de passar por sorte: o atributo
    `time` desses modulos vira _TimeSemMonotonic, e quem fez
    `from time import monotonic` tem o nome proprio trocado tambem.
    Modulos carregados DEPOIS do setup do fixture escapam da varredura
    (imports de producao acontecem na coleta)."""
    for mod in list(sys.modules.values()):
        nome = getattr(mod, '__name__', '') or ''
        if not (nome == 'scripts.aceite_1_live_demo'
                or nome.startswith('engine.')):
            continue
        d = getattr(mod, '__dict__', {})
        if d.get('time') is time:
            monkeypatch.setattr(mod, 'time', _TimeSemMonotonic(time))
        if d.get('monotonic') is time.monotonic:
            monkeypatch.setattr(mod, 'monotonic',
                                _TimeSemMonotonic(time).monotonic)


@pytest.fixture
def relogio_fake(monkeypatch, _sem_monotonic_real):
    """#290: utc e monotonic do MESMO clock fake, injetados no run, e o
    time do modulo readonly shimado pro MESMO mono (padrao _run_opcao_b
    pos-#287, sem tocar o time global). Devolve SimpleNamespace com
    .clock (dict mutavel) e .mono (funcao)."""
    clock = {'t': 1000500.0}

    def mono():
        return clock['t']

    monkeypatch.setattr(readonly, 'time', SimpleNamespace(
        monotonic=mono, time=time.time))
    return SimpleNamespace(clock=clock, mono=mono)
