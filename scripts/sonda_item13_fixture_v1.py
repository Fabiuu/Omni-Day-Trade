"""Adaptador de medicao DEMO para o harness multi-par em janela real.

So toca a fixture durante a chamada. O transporte e a corretora sao falsos.
A janela real usa o relogio monotonico do processo; antes e apos ela, a
fixture avanca virtualmente. O tempo de ACK nao e descontado como espera.
"""

import asyncio
import inspect
import json
import sys
from collections import defaultdict
from time import monotonic, monotonic_ns, time
from types import SimpleNamespace

from engine.application.borda_fases import BordaFases
from scripts.sonda_item13_v1 import Envio, Espera


def _harness_janela_real(fixture, real_windows):
    class RelogioBorda(dict):
        inicio = None
        fim = False

        def __getitem__(self, chave):
            if chave != 't' or self.inicio is None or self.fim:
                return super().__getitem__(chave)
            agora = fixture.E - 3.6 + (monotonic() - self.inicio)
            if agora >= fixture.E + 0.9:
                self.fim = True
                super().__setitem__(chave, agora)
            return agora

        def __setitem__(self, chave, valor):
            if chave != 't' or self.fim:
                return super().__setitem__(chave, valor)
            if self.inicio is None and valor >= fixture.E - 3.6:
                self.inicio = monotonic()
                real_windows.append(self)
            if self.inicio is None:
                super().__setitem__(chave, valor)

        def ativo(self):
            self['t']
            return self.inicio is not None and not self.fim

    fonte = inspect.getsource(fixture._run_multi)
    pinado = 'relogio' in inspect.signature(fixture._run_multi).parameters
    marcadores = {
        'async def fake_sleep(d):': (
            'async def fake_sleep(d):\n        if clock.ativo():\n'
            '            await asyncio.sleep(min(.010, max(d,.001)))\n'
            '            _aplicar_instantes()\n            return'),
        'async def fake_sleep_e8(d):': (
            'async def fake_sleep_e8(d):\n        if clock.ativo():\n'
            '            await fake_sleep(d)\n            return'),
    }
    if not pinado:
        marcadores["clock = {'t': clock_start}"] = 'clock = RelogioBorda(t=clock_start)'
    for marcador, troca in marcadores.items():
        if fonte.count(marcador) != 1:
            raise RuntimeError('fixture mudou, revise a instrumentacao')
        fonte = fonte.replace(marcador, troca)
    namespace = dict(fixture._run_multi.__globals__, RelogioBorda=RelogioBorda)
    exec(compile(fonte, '<fixture_local_janela_real>', 'exec'), namespace)
    return namespace['_run_multi'], RelogioBorda, pinado


def _prepara_cache_numba(runner):
    """Fixa NUMBA_CACHE_DIR antes do 1o import do numba no processo.

    Diagnóstico (item 13, 2026-12-11): o fechamento do loop travou com a
    thread de pré-aquecimento ainda compilando o JIT dos indicadores. O
    cache em disco do numba só é usado se NUMBA_CACHE_DIR estiver definido
    antes do 1o import do numba; sem ele, o cache cai no __pycache__ do
    pacote (só leitura no sandbox) e cada episódio recompila do zero. O
    runner já tem o helper (_fixa_numba_cache_dir), mas ele só roda dentro
    da task de pré-aquecimento — tarde demais se o loop já importou o
    numba por outro caminho. Chamar aqui, antes do caso rodar, garante o
    diretório gravável para todo o processo. Não corta o pré-aquecimento,
    não toca a janela de medição nem o critério p95.
    """
    diretorio = runner._fixa_numba_cache_dir()
    # stderr, nunca stdout: o harness parseia o stdout capturado como JSON.
    print(f'[sonda] cache numba: {diretorio}', file=sys.stderr, flush=True)
    return diretorio


async def medir_episodio(fixture, tmp_path, monkeypatch, capsys,
                         episodio, aquecimento):
    from websockets.protocol import OPEN
    from websockets.server import ServerProtocol

    runner = fixture.runner
    _prepara_cache_numba(runner)
    persistir = runner._persist_decision
    executar = runner.run
    a0a1 = BordaFases._espera_relogio
    b_inicio = BordaFases.b_inicio
    escrever = fixture.dry.Wire.write
    decisoes, por_task, parsers = {}, {}, {}
    esperas = defaultdict(list)
    em_b = set()
    envios, janelas = [], []
    harness, tipo_relogio, pinado = _harness_janela_real(fixture, janelas)

    def persist(*args, **kwargs):
        carimbo = monotonic_ns()
        resultado = persistir(*args, **kwargs)
        simbolo = kwargs['symbol']
        decisoes[simbolo] = carimbo
        por_task[asyncio.current_task()] = simbolo
        return resultado

    def espera(simbolo, fase, inicio, fim):
        if simbolo is not None and fim > inicio:
            spans = esperas[simbolo]
            spans.append(Espera(f'{simbolo}:{len(spans)}', fase, inicio, fim))

    async def aguardar_relogio(fases, alvo):
        simbolo = por_task.get(asyncio.current_task())
        fase = 'A1' if abs(alvo - (fases.entry_s - fases.a1_antes_s)) < 1e-6 else 'A0'
        inicio = monotonic_ns()
        await a0a1(fases, alvo)
        espera(simbolo, fase, inicio, monotonic_ns())

    async def marcar_b(fases, indice):
        em_b.add(asyncio.current_task())
        return await b_inicio(fases, indice)

    async def executar_medido(**kwargs):
        sleep = kwargs['sleep']

        async def sono(delay):
            task = asyncio.current_task()
            simbolo = por_task.get(task) if delay == .25 and task not in em_b else None
            inicio = monotonic_ns()
            await sleep(delay)
            espera(simbolo, 'B', inicio, monotonic_ns())

        return await executar(**{**kwargs, 'sleep': sono})

    def registrar(wire, dados):
        carimbo = monotonic_ns()
        parser = parsers.setdefault(wire, ServerProtocol(state=OPEN))
        parser.receive_data(dados)
        for event in parser.events_received():
            if not isinstance(event.data, (str, bytes)):
                continue
            try:
                pedido = json.loads(event.data)
            except ValueError:
                continue
            if 'buy' not in pedido:
                continue
            if len(janelas) != 1 or not janelas[0].ativo():
                raise AssertionError('escrita sem janela real instrumentada')
            simbolo = pedido['buy'].removeprefix('p-')
            envios.append(Envio(episodio, aquecimento, simbolo, decisoes[simbolo],
                                carimbo, tuple(esperas[simbolo])))
        return escrever(wire, dados)

    monkeypatch.setattr(fixture, '_run_multi', harness)
    monkeypatch.setattr(runner, 'run', executar_medido)
    monkeypatch.setattr(runner, '_persist_decision', persist)
    monkeypatch.setattr(BordaFases, '_espera_relogio', aguardar_relogio)
    monkeypatch.setattr(BordaFases, 'b_inicio', marcar_b)
    monkeypatch.setattr(fixture.dry.Wire, 'write', registrar)
    caso = fixture.test_e2e_4_pares_pernas_disjuntas_4_compras_sem_teto
    if pinado:
        from engine.data import deriv_demo_readonly

        clock = tipo_relogio()

        def mono():
            return clock['t']

        monkeypatch.setattr(deriv_demo_readonly, 'time',
                            SimpleNamespace(monotonic=mono, time=time))
        await caso(tmp_path, monkeypatch, capsys,
                   SimpleNamespace(clock=clock, mono=mono))
    else:
        await caso(tmp_path, monkeypatch, capsys)
    rows = [json.loads(line) for line in
            (tmp_path / 'work' / 'cycle-log.jsonl').read_text().splitlines()]
    late = ('tardio', 'atraso', 'sem_margem_envio', 'corte_dispatch',
            'dispatch_window_missed')
    if any(any(k in str(row.get('gate_reason', '')).casefold() for k in late)
           for row in rows):
        raise AssertionError('recusa por atraso no episodio')
    # Sem teto por borda: os 4 pares de pernas disjuntas enviam.
    if len(envios) != 4 or len({e.simbolo for e in envios}) != 4:
        raise AssertionError('esperados quatro envios distintos em DEMO simulado')
    for envio in envios:
        envio.tempos_ns()
    return envios
