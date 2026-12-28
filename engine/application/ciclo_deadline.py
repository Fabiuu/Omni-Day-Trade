"""Deadline global do ciclo (bug 25): profiling por etapa, cancelamento
DURO e onda unica paralela com rate.

Contexto: o deadline de 40s do bug 24 so cobria a coleta de votos a
partir de uma ancora tardia (fim do prep). Em campo o ciclo fechou em
105s: prep sequencial, ondas de votacao em serie (cada onda com teto
proprio de 40s) e waits que nao cancelam de verdade (asyncio.wait_for
espera a tarefa ignorar o cancelamento - shield, except CancelledError
com retry, compute sincrono) somavam fora do deadline.

Este modulo e a primitiva unica:
- ProfilerEtapas: timestamps (mono + utc) e duracao por etapa, com o
  restante do deadline em cada marca; snapshot pronto para o log.
- aguardar_com_deadline_duro: estouro cancela e ABANDONA apos uma
  graca curta - nunca espera quem ignora cancelamento. A tarefa
  abandonada tem o resultado/excecao consumidos por callback (sem
  warning de excecao nao recuperada) e NUNCA decide nada: quem chamou
  ja seguiu com o que tinha (ABSTAIN/neutro/fallback).
- onda_unica: TODOS os itens numa onda so, concorrencia por semaforo
  + rate de arranque (intervalo minimo entre inicios), deadline
  GLOBAL unico: no estouro os pendentes sao cancelados/abandonados e
  o resultado sai na ordem do ranking com ok/timeout/erro por item.
  Nao compra, nao reserva, nao despacha.
"""
import asyncio
import contextvars
import math
import time

from engine.data import saude_fontes

# Bug 33/35: corte de decisao em 35s (janela E-40, coleta
# T+28=E-12, consumo 7s ate E-5, dispatch alinhado na grade).
DEADLINE_CICLO_S = 35.0
GRACA_CANCELAMENTO_S = 0.25

# Marca de contexto das tasks filhas do deadline/onda: quem injeta
# relogio/sleep de cenario usa isto para saber que o sleep da filha
# e espera do ciclo (avanca o relogio do cenario), nao loop de fundo.
# Sem a marca, a filha dormindo no relogio injetado nunca acorda
# enquanto o chamador espera o teto em segundos reais.
_CTX_FILHA_DEADLINE = contextvars.ContextVar(
    'odt_filha_deadline', default=False)


def filha_deadline_ativa():
    return _CTX_FILHA_DEADLINE.get()


async def _com_marca(coro):
    token = _CTX_FILHA_DEADLINE.set(True)
    try:
        return await coro
    finally:
        _CTX_FILHA_DEADLINE.reset(token)


def _num(v):
    return type(v) in (int, float) and not isinstance(v, bool) \
        and math.isfinite(v)


class ProfilerEtapas:
    """Marcas de etapa do ciclo: inicio/fim mono+utc, duracao e
    restante do deadline global em cada fechamento.

    clock/utc injetaveis (testes com relogio fake). Etapa nao alcancada
    nao aparece - nunca inventa zero. Reabrir a mesma etapa soma a
    duracao e mantem o primeiro inicio (prep repetido por par)."""

    def __init__(self, *, deadline_mono=None, clock=None, utc=None):
        if deadline_mono is not None and not _num(deadline_mono):
            raise ValueError('invalid_deadline_mono')
        self._deadline = deadline_mono
        self._clock = clock or time.monotonic
        self._utc = utc or time.time
        self._t0 = self._clock()
        self._utc0 = self._utc()
        self._abertas = {}
        self._etapas = {}

    @property
    def deadline_mono(self):
        return self._deadline

    def restante_s(self):
        if self._deadline is None:
            return None
        return self._deadline - self._clock()

    def estourou(self):
        r = self.restante_s()
        return r is not None and r <= 0

    def abre(self, etapa):
        if type(etapa) is not str or not etapa:
            raise ValueError('invalid_etapa')
        self._abertas[etapa] = (self._clock(), self._utc())
        return self

    def fecha(self, etapa, *, status=None):
        ini = self._abertas.pop(etapa, None)
        agora, agora_utc = self._clock(), self._utc()
        if ini is None:
            ini = (agora, agora_utc)
        dur = max(0.0, agora - ini[0])
        atual = self._etapas.get(etapa)
        if atual is None:
            atual = {
                'inicio_offset_s': round(ini[0] - self._t0, 3),
                'inicio_utc': round(ini[1], 3),
                'duracao_s': 0.0,
                'vezes': 0,
            }
            self._etapas[etapa] = atual
        atual['duracao_s'] = round(atual['duracao_s'] + dur, 3)
        atual['fim_offset_s'] = round(agora - self._t0, 3)
        atual['fim_utc'] = round(agora_utc, 3)
        atual['vezes'] += 1
        if status is not None:
            atual['status'] = str(status)
        r = self.restante_s()
        if r is not None:
            atual['deadline_restante_s'] = round(r, 3)
        return atual

    def marca(self, etapa, duracao_s, *, status=None):
        """Registra duracao ja medida fora (compat com marcas legadas)."""
        if not _num(duracao_s) or duracao_s < 0:
            return None
        self.abre(etapa)
        ini_mono, ini_utc = self._abertas[etapa]
        self._abertas[etapa] = (ini_mono - float(duracao_s),
                                ini_utc - float(duracao_s))
        return self.fecha(etapa, status=status)

    def snapshot(self):
        out = {
            'inicio_utc': round(self._utc0, 3),
            'decorrido_s': round(self._clock() - self._t0, 3),
            'etapas': {k: dict(v) for k, v in self._etapas.items()},
        }
        if self._deadline is not None:
            out['deadline_s'] = round(self._deadline - self._t0, 3)
            out['deadline_restante_s'] = round(self.restante_s(), 3)
            out['deadline_estourado'] = self.estourou()
        return out

    def duracoes(self):
        """{etapa_s: duracao} no formato timing_etapas_s legado."""
        return {k + '_s': v['duracao_s']
                for k, v in self._etapas.items()}


def _consome_abandonada(task):
    # Resultado tardio de tarefa abandonada e descartado em silencio:
    # nunca decide, nunca loga texto de excecao (pode carregar dado).
    try:
        if not task.cancelled():
            task.exception()
    except Exception as exc:
        # So a classe conta (saude_fontes nunca guarda texto).
        saude_fontes.fallback('ciclo_deadline_consume_abandonada', exc)


async def aguardar_com_deadline_duro(coro_ou_task, *, timeout_s=None,
                                     deadline_mono=None, clock=None,
                                     graca_s=GRACA_CANCELAMENTO_S):
    """Await com teto DURO: no estouro cancela, espera no maximo
    graca_s e ABANDONA (raise TimeoutError) mesmo se a tarefa ignorar
    o cancelamento. Diferente de asyncio.wait_for, que so levanta
    quando a tarefa finalmente morre - com shield/retry isso era o
    ciclo de 105s. Cancelamento EXTERNO propaga (e cancela a filha)."""
    if clock is None:
        clock = asyncio.get_running_loop().time
    if timeout_s is not None and (not _num(timeout_s) or timeout_s < 0):
        raise ValueError('invalid_timeout_s')
    if deadline_mono is not None and not _num(deadline_mono):
        raise ValueError('invalid_deadline_mono')
    if not _num(graca_s) or graca_s < 0:
        raise ValueError('invalid_graca_s')
    teto = timeout_s
    if deadline_mono is not None:
        restante = deadline_mono - clock()
        teto = restante if teto is None else min(teto, restante)
    task = coro_ou_task if isinstance(coro_ou_task, asyncio.Task) \
        else asyncio.ensure_future(_com_marca(coro_ou_task))
    if teto is None:
        return await task
    try:
        done, _ = await asyncio.wait({task}, timeout=max(0.0, teto))
    except asyncio.CancelledError:
        task.cancel()
        raise
    if done:
        return task.result()
    task.cancel()
    if graca_s > 0:
        try:
            await asyncio.wait({task}, timeout=graca_s)
        except asyncio.CancelledError:
            task.add_done_callback(_consome_abandonada)
            raise
    if not task.done():
        task.add_done_callback(_consome_abandonada)
    else:
        _consome_abandonada(task)
    raise TimeoutError('deadline_duro')


async def onda_unica(itens, fn, *, concorrencia=8,
                     rate_intervalo_s=0.0, deadline_mono=None,
                     timeout_s=None, clock=None, sleep=None,
                     graca_s=GRACA_CANCELAMENTO_S, profiler=None,
                     etapa=None, ao_concluir=None,
                     orcamento_minimo_item_s=0.0):
    """Uma onda so: todos os itens, semaforo de concorrencia + rate de
    arranque, deadline global unico que cancela os pendentes.

    Retorna {item: (status, valor)} na ordem de entrada (ranking),
    status ok|timeout|erro; duplicados entram uma vez. Item que nem
    arrancou ate o deadline = timeout (nunca chama fn tarde). Erro de
    um item nao derruba os demais; cancelamento externo propaga."""
    if clock is None:
        clock = asyncio.get_running_loop().time
    sleep = sleep or asyncio.sleep
    if type(concorrencia) is not int or isinstance(concorrencia, bool) \
            or not 1 <= concorrencia <= 64:
        raise ValueError('invalid_concorrencia')
    if not _num(rate_intervalo_s) or rate_intervalo_s < 0:
        raise ValueError('invalid_rate_intervalo_s')
    if deadline_mono is not None and not _num(deadline_mono):
        raise ValueError('invalid_deadline_mono')
    if timeout_s is not None and (not _num(timeout_s) or timeout_s <= 0):
        raise ValueError('invalid_timeout_s')
    if not _num(orcamento_minimo_item_s) \
            or orcamento_minimo_item_s < 0:
        raise ValueError('invalid_orcamento_minimo_item_s')
    fila, vistos = [], set()
    for item in itens or ():
        if item in vistos:
            continue
        vistos.add(item)
        fila.append(item)
    if not fila:
        return {}
    deadline = deadline_mono
    if timeout_s is not None:
        teto = clock() + float(timeout_s)
        deadline = teto if deadline is None else min(deadline, teto)
    sem = asyncio.Semaphore(concorrencia)
    trava_rate = asyncio.Lock()
    proximo_arranque = {'mono': None}

    async def _arranca():
        # Rate: inicios espacados de rate_intervalo_s (burst de LLM/
        # rede espalhado); espera nunca passa do deadline global.
        if not rate_intervalo_s:
            return True
        async with trava_rate:
            agora = clock()
            alvo = proximo_arranque['mono']
            if alvo is None or alvo <= agora:
                proximo_arranque['mono'] = agora + rate_intervalo_s
                return True
            if deadline is not None and alvo >= deadline:
                return False
            proximo_arranque['mono'] = alvo + rate_intervalo_s
            espera = alvo - agora
        await sleep(espera)
        return deadline is None or clock() < deadline

    async def _um(item):
        # Semaforo com deadline: enfileirado alem do teto = timeout
        # sem chamar fn (o gather legado esperava a fila inteira).
        resultado = None
        if deadline is not None:
            restante = deadline - clock()
            if restante <= 0:
                resultado = (item, ('timeout', None))
            else:
                try:
                    await aguardar_com_deadline_duro(
                        sem.acquire(), timeout_s=restante, clock=clock,
                        graca_s=graca_s)
                except TimeoutError:
                    resultado = (item, ('timeout', None))
        else:
            await sem.acquire()
        if resultado is None:
            try:
                if not await _arranca():
                    resultado = (item, ('timeout', None))
                elif deadline is not None and clock() >= deadline:
                    resultado = (item, ('timeout', None))
                elif deadline is not None and orcamento_minimo_item_s \
                        and deadline - clock() \
                        < orcamento_minimo_item_s:
                    # Orcamento: item do fim da fila sem tempo
                    # minimo pra fechar nao arranca nem consome
                    # LLM/rede; timeout registrado, topo priorizado.
                    resultado = (item, ('timeout', None))
                else:
                    try:
                        valor = await aguardar_com_deadline_duro(
                            fn(item), deadline_mono=deadline,
                            clock=clock, graca_s=graca_s)
                        resultado = (item, ('ok', valor))
                    except TimeoutError:
                        resultado = (item, ('timeout', None))
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        resultado = (item, ('erro', exc))
            finally:
                sem.release()
        if ao_concluir is not None:
            # Bug 29: salva/consome conforme chega, fora do semaforo
            # (slot libera pro proximo par) e antes do corte da onda
            # descartar quem ja fechou. Erro do callback nao derruba
            # a onda nem os demais pares.
            try:
                await ao_concluir(resultado[0], resultado[1][0],
                                  resultado[1][1])
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                saude_fontes.fallback('onda_ao_concluir', exc)
        return resultado

    if profiler is not None and etapa:
        profiler.abre(etapa)
    try:
        resultados = await asyncio.gather(
            *(_com_marca(_um(i)) for i in fila))
    finally:
        if profiler is not None and etapa:
            profiler.fecha(etapa)
    por_item = dict(resultados)
    return {i: por_item[i] for i in fila}
