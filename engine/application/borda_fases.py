"""Coordenador de fases da borda multi (item 8).

Quando a borda aprovou mais de um contrato, cada contrato roda o tail de compra
numa task propria e este coordenador ORDENA tres turnos, sempre na ordem de
prioridade (indice 0 = maior confianca):

  A0  cotacao (rede) de cada contrato a partir de E - a0_antes_s
      (bug 25: em PARALELO por ranking com timeout duro por cotacao
      quando a0_paralelo=True; legado em serie por default);
  A1  reserva local (gate + exposicao + intent + kernel), em serie, so depois de
      TODAS as A0 terminarem e a partir de E - a1_antes_s (created_ms fresco);
  B   dispatch + recibo, em serie, depois de E (a janela [E, E+5s] e checada pelo
      proprio tail no seu turno).

Nada aqui fala com rede, banco ou corretora: so ordem, relogio injetado e o
registro das reservas para o fechamento das pendentes (resolved_no_buy) no
chamador. Um contrato que sai por qualquer motivo chama fim(idx) e libera os
seguintes: nenhum turno fica preso.
"""

import asyncio

IDADE_MAX_PROPOSAL_S = 4.0
A0_ANTES_S = 3.2
A1_ANTES_S = 0.35


class BordaFases:
    def __init__(self, n, *, utc, sleep, entry_s, a0_antes_s=A0_ANTES_S,
                 a1_antes_s=A1_ANTES_S, idade_max_proposal_s=IDADE_MAX_PROPOSAL_S,
                 passo_s=0.001, a0_paralelo=False, quote_timeout_s=None,
                 clock=None):
        if type(n) is not int or isinstance(n, bool) or n < 1:
            raise ValueError('n_invalido')
        if not callable(utc) or not callable(sleep):
            raise ValueError('utc_e_sleep_obrigatorios')
        self.n = n
        self.utc = utc
        self.sleep = sleep
        self.entry_s = entry_s
        self.a0_antes_s = a0_antes_s
        self.a1_antes_s = a1_antes_s
        self.idade_max_proposal_s = idade_max_proposal_s
        self.passo_s = passo_s
        if a0_paralelo not in (True, False):
            raise ValueError('a0_paralelo_invalido')
        if quote_timeout_s is not None and (
                type(quote_timeout_s) not in (int, float)
                or isinstance(quote_timeout_s, bool)
                or not quote_timeout_s > 0):
            raise ValueError('quote_timeout_invalido')
        self.a0_paralelo = a0_paralelo
        self.quote_timeout_s = quote_timeout_s
        self._a0_tempos = {}
        self._clock = clock
        self._fim = {'a0': set(), 'a1': set(), 'b': set()}
        # Eventos por (estagio, idx), criados sob demanda no loop:
        # a barreira/turno espera o evento, sem poll de passo_s.
        # Poll concorrente (bug 25, A0 paralelo) fazia cada espera
        # avancar o relogio injetado de cenario a cada iteracao
        # enquanto a cotacao aguardava a rede, e o A1 caia ora antes
        # ora depois da borda (final_timing_invalid intermitente).
        self._eventos = {}
        self._reservas = {}
        self._despachadas = set()
        self.abortada = None

    async def _espera_relogio(self, alvo_s):
        while self.utc() < alvo_s:
            await self.sleep(self.passo_s)

    def _evento(self, estagio, idx):
        ev = self._eventos.get((estagio, idx))
        if ev is None:
            ev = asyncio.Event()
            if idx in self._fim[estagio]:
                ev.set()
            self._eventos[(estagio, idx)] = ev
        return ev

    def _marca_fim(self, estagio, idx):
        self._fim[estagio].add(idx)
        ev = self._eventos.get((estagio, idx))
        if ev is not None:
            ev.set()

    async def _espera_turno(self, estagio, idx):
        for j in range(idx):
            await self._evento(estagio, j).wait()

    async def a0(self, idx, fn):
        """Turno A0: espera E - a0_antes_s; legado espera a vez (serie
        por ranking), a0_paralelo dispara todas as cotacoes juntas.
        Timeout duro por cotacao (quote_timeout_s): estouro cancela/
        abandona e levanta TimeoutError so neste contrato - os demais
        seguem e a barreira A1 nao fica presa. Libera sempre."""
        await self._espera_relogio(self.entry_s - self.a0_antes_s)
        if not self.a0_paralelo:
            await self._espera_turno('a0', idx)
        _t0 = self._clock() if self._clock else None
        try:
            if self.quote_timeout_s is None:
                return await fn()
            from engine.application.ciclo_deadline import (
                aguardar_com_deadline_duro)
            return await aguardar_com_deadline_duro(
                fn(), timeout_s=float(self.quote_timeout_s),
                clock=self._clock)
        finally:
            if _t0 is not None and self._clock is not None:
                self._a0_tempos[idx] = round(
                    self._clock() - _t0, 3)
            self._marca_fim('a0', idx)

    def a0_tempos(self):
        return dict(self._a0_tempos)

    async def a1_inicio(self, idx):
        """Barreira A1: todas as A0 terminadas, relogio >= E - a1_antes_s e a
        vez deste indice. O chamador roda a reserva (sincrona) e chama a1_fim."""
        for j in range(self.n):
            await self._evento('a0', j).wait()
        await self._espera_relogio(self.entry_s - self.a1_antes_s)
        await self._espera_turno('a1', idx)

    def a1_fim(self, idx):
        self._marca_fim('a1', idx)

    async def b_inicio(self, idx):
        """Turno B: so depois que todos os A1 terminaram e os B anteriores
        acabaram (dispatch+recibo ou saida)."""
        for j in range(self.n):
            await self._evento('a1', j).wait()
        await self._espera_turno('b', idx)

    def b_fim(self, idx):
        self._marca_fim('b', idx)

    def fim(self, idx):
        """Saida de qualquer ponto: libera todos os turnos deste indice."""
        for estagio in ('a0', 'a1', 'b'):
            self._marca_fim(estagio, idx)

    def registra(self, idx, **info):
        self._reservas.setdefault(idx, {}).update(info)

    def info(self, idx):
        return dict(self._reservas.get(idx, {}))

    def aborta(self, motivo):
        """Recusa de API nao-tempo: os contratos seguintes da borda nao compram."""
        if self.abortada is None:
            self.abortada = motivo

    def marca_despachada(self, idx):
        self._despachadas.add(idx)

    def pendentes(self):
        """Indices com reserva registrada (chave 'did') que nunca chegaram ao
        dispatch: o chamador fecha cada um como resolved_no_buy."""
        return [i for i in sorted(self._reservas)
                if self._reservas[i].get('did') is not None
                and i not in self._despachadas]

    def proposal_velho(self, recebido_mono, agora_mono):
        """True se a idade do proposal passou do corte local (nao envia)."""
        return (agora_mono - recebido_mono) > self.idade_max_proposal_s

    def idade_proposal_s(self, recebido_mono, agora_mono):
        return round(agora_mono - recebido_mono, 3)


async def reservar_em_fases(fases, idx, *, quote, gate, exposicao, reserva):
    """Fases A0 e A1 de UM contrato. quote: callable sem args que devolve um
    awaitable (cotacao). gate: () -> motivo|None. exposicao: () -> (bool, motivo).
    reserva: (cotacao) -> result (sincrono). Devolve (status, motivo, result,
    cotacao) com status 'ok' | 'gate' | 'exposicao'. O A1 do contrato sempre
    termina (finally) para nao prender os seguintes."""
    try:
        cot = await fases.a0(idx, quote)
    except TimeoutError:
        # Cotacao estourou o teto: contrato fora SEM prender A1/B dos
        # demais (a0 ja liberou a barreira no finally).
        fases.a1_fim(idx)
        return ('timeout', 'quote_timeout', None, None)
    await fases.a1_inicio(idx)
    try:
        motivo = gate()
        if motivo is not None:
            return ('gate', motivo, None, cot)
        permitido, motivo_exp = exposicao()
        if not permitido:
            return ('exposicao', motivo_exp, None, cot)
        return ('ok', None, reserva(cot), cot)
    finally:
        fases.a1_fim(idx)


async def executar_em_fases(reservas, *, gate, aplicar, utc, sleep, entry_s,
                            fechar_pendentes, a0_paralelo=False,
                            quote_timeout_s=None, clock=None):
    """Borda multi (N>1): um aplicar por contrato, TODOS em paralelo, mas a
    ordem real e imposta por BordaFases (A0 em serie, A1 em serie, B em
    serie, por prioridade = ordem de reservas). aplicar(r, fase) recebe
    fase=dict(fases, idx, gate). Qualquer saida de um contrato o libera.
    fechar_pendentes(fases) (sincrono) roda SEMPRE no fim. Retorna o mesmo
    formato de executar_reservas_async."""
    if not callable(gate) or not callable(aplicar) or not callable(fechar_pendentes):
        raise ValueError('gate_aplicar_fechar_obrigatorios')
    fases = BordaFases(len(reservas), utc=utc, sleep=sleep, entry_s=entry_s,
                       a0_paralelo=a0_paralelo,
                       quote_timeout_s=quote_timeout_s, clock=clock)

    async def _um(idx, r):
        try:
            await aplicar(r, dict(fases=fases, idx=idx, gate=gate))
        finally:
            fases.fim(idx)

    _tasks = []
    try:
        _tasks = [asyncio.ensure_future(_um(i, r))
                  for i, r in enumerate(reservas[:-1])]
        try:
            _ult = await _um(len(reservas) - 1, reservas[-1])
        except asyncio.CancelledError:
            for _t in _tasks:
                _t.cancel()
            raise
        except Exception as _exc_ult:
            _ult = _exc_ult
        res = list(await asyncio.gather(*_tasks, return_exceptions=True)) + [_ult]
    finally:
        fechar_pendentes(fases)
    erro = next((x for x in res if isinstance(x, BaseException)), None)
    if erro is not None:
        raise erro
    executadas = []
    bloqueadas = []
    for i, r in enumerate(reservas):
        motivo = fases.info(i).get('bloqueio')
        if motivo is None:
            executadas.append(r)
        else:
            bloqueadas.append({'reserva': r, 'motivo': motivo})
    return {'executadas': executadas, 'bloqueadas': bloqueadas,
            'gate_chamadas': len(reservas)}
