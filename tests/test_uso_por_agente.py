"""Uso do provedor POR AGENTE (assistente 30/11; gap do registro: sem
uso_provedor na linha de voto). Local, sem rede."""
import asyncio

from engine.agents.base import DirectionalAgent
from engine.agents.llm import BudgetedLlmClient

VOTO = '{"direction":"CALL","confidence":0.7,"rationale":"x"}'


class _Inner:
    """Cliente compartilhado: last_uso e sobrescrito por cada chamada."""
    last_uso = None

    def __init__(self):
        self.uso_por_agente = {}

    async def complete(self, system, user, model, *, agent=None):
        n = {'favor': 111, 'contra': 222}[agent]
        await asyncio.sleep(0.0 if agent == 'contra' else 0.01)
        self.last_uso = dict(prompt_chars=n, completion_tokens=n)
        self.uso_por_agente[agent] = dict(self.last_uso)
        # contra devolve depois de favor ter sobrescrito last_uso
        await asyncio.sleep(0.03 if agent == 'contra' else 0.0)
        return VOTO


class _N:
    def __init__(self, name):
        self.name = name


def _roda(flag, monkeypatch):
    if flag:
        monkeypatch.setenv('ODT_USO_POR_AGENTE', '1')
    else:
        monkeypatch.delenv('ODT_USO_POR_AGENTE', raising=False)
    cli = BudgetedLlmClient(_Inner(), 5)
    ags = [DirectionalAgent(_N(n), cli, 'm', system_prompt='j',
                            source_keys=('fechamentos',)) for n in ('favor', 'contra')]

    async def go():
        return await asyncio.gather(*[
            a.analyze_direction('c', {'fechamentos': [1.1], 'symbol': 'E'})
            for a in ags])
    rs = asyncio.run(go())
    assert all(r['status'] == 'available' for r in rs)
    return ags


def test_on_cada_agente_ve_o_proprio_uso(monkeypatch):
    a, b = _roda(True, monkeypatch)
    assert a.last_uso_provedor['prompt_chars'] == 111
    assert b.last_uso_provedor['prompt_chars'] == 222


def test_off_e_legado_compartilhado(monkeypatch):
    a, b = _roda(False, monkeypatch)
    # legado: contra le o last_uso sobrescrito por favor (o gap provado)
    assert a.last_uso_provedor['prompt_chars'] == 111
    assert b.last_uso_provedor['prompt_chars'] == 111


def test_launcher_liga_flag():
    from pathlib import Path
    s = (Path(__file__).resolve().parents[1] / 'scripts'
         / 'launcher_demo_continuo.py').read_text()
    assert "'ODT_USO_POR_AGENTE': '1'" in s
