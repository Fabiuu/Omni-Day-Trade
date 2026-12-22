"""Ligacao da analise continua no runner vivo (frente 2, empilhada
sobre o scheduler): staging por par FORA da borda + loop do scheduler.

Mapa da auditoria desta frente:
- JA EXISTIA: scheduler escalonado com cache/cota e dispatch por
  decisao (analise_continua/dispatch_multi_ciclo), coleta/voto/
  evidence do pipeline da borda (collect_context_role_inputs,
  build_team/Orchestrator.collect_forex_votes, select), staging 3B
  por par (_aprovados_borda[symbol]['pk_3b'] + _staged_3b) consumido
  pelo dispatch pos-pipeline com gate/aplicador de sempre.
- COMPLETADO: o pacote staged fora da borda entra no MESMO staging
  3B da borda (mesclar_staging_na_borda): par ja staged pela borda
  vence (evidence mais fresca), pacote expirado/divergente nunca
  entra (fail-closed), e o dispatch segue sendo o da borda (plano,
  cadeia do stake, limite diario, HALT/PAUSAR re-lido por contrato).
- DO ZERO (este modulo): StagingContinuo (pacote por par com TTL e
  vinculo symbol/direction/payout), o loop do scheduler no runner
  (dorme ate o proximo vencimento, guarda fora-da-borda, HALT antes
  de analisar, erro isolado nunca derruba o runner) e o aplicador
  do staging para o dispatch continuo fora da borda (dry/soak).

Compra fora da borda no vivo (empilhada sobre a ligacao do
staging): o tail de compra foi desamarrado da grade M15 - com
continuo=True ele fixa entry_s = entry_continuo_s(agora) (instante
da decisao + lead curto, inteiro) e roda o MESMO corpo (espera
entry-1,5s, janela +-5s, reserva, dispatch entry..entry+5s,
protecoes intactas), sem tocar _entries_puladas/_despacho da
borda. aplicar_continuo_vivo e o aplicador desse caminho: guarda
fora-da-borda re-checada ANTES de consumir o staging (decisao que
termina dentro da guarda nao compete com o pipeline da borda;
pacote preservado para o merge 3B, fail-closed). Sem claim de
edge: dry/soak prova fiacao/protecoes, nao acerto.

Puro/injetavel: sem IO, sem socket, sem DEMO/REAL; analisar, gate,
aplicar, relogio e sono sao injetados pelo runner.
"""
import asyncio
import math
import time

from engine.application.analise_continua import rodada_continua
from engine.data import saude_fontes
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112

# Pacote staged vale ate a proxima borda com folga: TTL default menor
# que o intervalo do scheduler (300s) para evidence velha nunca
# despachar; configuravel pelo runner.
TTL_STAGING_PADRAO_S = 240.0
# Guarda fora-da-borda: nao analisa/despacha dentro de
# [borda-guard, borda+guard] para nao competir com o pipeline da
# borda (coleta/voto LLM) nem com o dispatch pos-pipeline.
GUARD_BORDA_PADRAO_S = 100.0
DURACAO_BORDA_S = 900.0
# Lead do entry continuo: entry = floor(agora) + lead (inteiro, o
# binder exige entry_ms int). O tail espera entry-1,5s, reserva na
# janela (evidence: 0 < entry-now <= 60s) e despacha em
# entry..entry+5s - mesmo desenho temporal da borda, sem a grade
# M15. Lead 3s da 1,5-2,5s de espera antes da reserva sem
# envelhecer a evidence da decisao.
LEAD_ENTRY_CONTINUO_S = 3


def entry_continuo_s(agora, lead_s=LEAD_ENTRY_CONTINUO_S):
    """Entry da decisao continua: inteiro, futuro curto, fora da
    grade da borda. Fail-closed em relogio/lead invalidos."""
    if type(agora) not in (int, float) or isinstance(agora, bool) \
            or not math.isfinite(agora) or agora <= 0:
        raise ValueError('agora_invalido')
    if type(lead_s) is not int or not 2 <= lead_s <= 60:
        raise ValueError('lead_entry_invalido')
    return int(math.floor(float(agora))) + lead_s


def _positivo(nome, valor):
    if type(valor) not in (int, float) or isinstance(valor, bool) \
            or not math.isfinite(valor) or valor <= 0:
        raise ValueError(nome + '_invalido')
    return float(valor)


class StagingExpirado(RuntimeError):
    """Pacote staged ausente/expirado/divergente: nao despacha."""


class StagingContinuo:
    """Um pacote por par: candidato + pk (evidence) + instante.

    Registrar exige candidato do MESMO par com direction CALL/PUT;
    obter() so devolve pacote fresco (idade < ttl) e, quando a
    direction esperada e dada, identica a staged (vinculo de
    evidence: symbol/direction nunca trocam entre staging e
    dispatch). Expirado e removido na leitura (fail-closed)."""

    def __init__(self, *, ttl_s=TTL_STAGING_PADRAO_S, clock=None):
        self._ttl = _positivo('ttl_s', ttl_s)
        self._clock = clock or time.time
        self._pacotes = {}

    @property
    def ttl_s(self):
        return self._ttl

    def registrar(self, symbol, candidato, pk, agora=None):
        if symbol not in FOREX_UNIVERSE_20261112:
            raise ValueError('symbol_fora_do_universo')
        if type(candidato) is not dict \
                or candidato.get('symbol') != symbol \
                or candidato.get('direction') not in ('CALL', 'PUT'):
            raise ValueError('candidato_divergente_do_staging')
        if type(pk) is not dict or pk.get('symbol') != symbol \
                or pk.get('direction') != candidato['direction']:
            raise ValueError('pk_divergente_do_staging')
        agora = self._clock() if agora is None else agora
        self._pacotes[symbol] = {
            'symbol': symbol, 'candidato': dict(candidato),
            'pk': pk, 'staged_epoch': float(agora)}
        return self._pacotes[symbol]

    def obter(self, symbol, *, direction=None, agora=None):
        pacote = self._pacotes.get(symbol)
        if pacote is None:
            return None
        agora = self._clock() if agora is None else agora
        if agora - pacote['staged_epoch'] >= self._ttl:
            del self._pacotes[symbol]
            return None
        if direction is not None \
                and pacote['candidato']['direction'] != direction:
            return None
        return pacote

    def consumir(self, symbol, *, direction=None, agora=None):
        """Obter + remover: pacote consumido nunca re-despacha."""
        pacote = self.obter(symbol, direction=direction, agora=agora)
        if pacote is not None:
            self._pacotes.pop(symbol, None)
        return pacote

    def frescos(self, agora=None):
        agora = self._clock() if agora is None else agora
        return [s for s in list(self._pacotes)
                if self.obter(s, agora=agora) is not None]

    def __len__(self):
        return len(self._pacotes)


def mesclar_staging_na_borda(staging, aprovados_borda, staged_3b,
                             agora=None):
    """COMPLETADO: pacotes frescos fora-da-borda entram no staging
    3B da borda (mesmo formato pk_3b/multi_3b). Par ja staged pela
    borda vence e o pacote continuo e consumido/descartado (nunca
    sobrescreve evidence da borda). Retorna simbolos mesclados."""
    mesclados = []
    for symbol in staging.frescos(agora=agora):
        pacote = staging.consumir(symbol, agora=agora)
        if pacote is None or symbol in staged_3b:
            continue
        aprovados_borda.setdefault(symbol, {})['pk_3b'] = dict(
            pacote['pk'], multi_3b=True, continuo=True)
        staged_3b.append(symbol)
        mesclados.append(symbol)
    return mesclados


def aplicar_do_staging(staging, aplicar_pk):
    """Aplicador do dispatch continuo: reserva -> pk fresco do
    staging (vinculo symbol/direction) -> aplicar_pk(pk, reserva).
    Pacote ausente/expirado/divergente levanta StagingExpirado
    (fail-closed: a decisao ja reivindicada nao re-compra)."""
    if not callable(aplicar_pk):
        raise ValueError('aplicar_pk_obrigatorio')

    async def aplicar(reserva):
        pacote = staging.consumir(
            reserva.get('symbol'),
            direction=reserva.get('direction'))
        if pacote is None:
            raise StagingExpirado(
                'staging_ausente_ou_expirado:%s' % reserva.get('symbol'))
        return await aplicar_pk(pacote['pk'], reserva)

    return aplicar


class GuardaBordaContinua(RuntimeError):
    """Decisao continua terminou dentro da guarda da borda: nao
    despacha fora da borda (nao compete com o pipeline/dispatch da
    borda) e o pacote staged fica preservado para o merge 3B."""


def aplicar_continuo_vivo(staging, tail, *, agora,
                          guard_borda_s=GUARD_BORDA_PADRAO_S, log=None):
    """Aplicador VIVO da decisao continua: reserva do dispatch
    (mesmo plano/gate de sempre) -> pacote fresco do staging
    (vinculo symbol/direction, consumido uma vez) -> tail de compra
    do runner com continuo=True (entry desamarrado da grade M15,
    settle em task paralela via multi_3b). A guarda fora-da-borda e
    re-checada ANTES de consumir: analise que atravessa a guarda
    nao compra fora da borda nem perde o pacote (merge 3B segue
    possivel com todas as protecoes re-lidas na borda)."""
    if not callable(tail) or not callable(agora):
        raise ValueError('tail_e_agora_obrigatorios')

    async def aplicar_pk(pk, reserva):
        pacote_conf = pk.get('confianca_bruta')
        conf_3b = {
            'proposal_id': reserva['proposal_id'],
            'symbol': reserva['symbol'],
            'direction': reserva['direction'],
            'confianca_bruta': pacote_conf,
            'decided_epoch': int(agora())}
        resultado = await tail(
            dict(pk, multi_3b=True, continuo=True),
            conf_3b=conf_3b, continuo=True)
        if log is not None:
            try:
                log(symbol=reserva['symbol'],
                    direction=reserva['direction'], approved=False,
                    gate_reason='analise_continua_despacho',
                    cycle_id=pk.get('cycle_id'),
                    resultado=str(resultado)[:40])
            except Exception as exc:
                saude_fontes.fallback(
                    'analise_continua_despacho_log', exc)
        return resultado

    aplicar_staging = aplicar_do_staging(staging, aplicar_pk)

    async def aplicar(reserva):
        if dentro_da_guarda_borda(agora(), guard_borda_s):
            if log is not None:
                try:
                    log(symbol=reserva.get('symbol'),
                        direction=reserva.get('direction'),
                        approved=False,
                        gate_reason='analise_continua_guarda_borda')
                except Exception as exc:
                    saude_fontes.fallback(
                        'analise_continua_guarda_log', exc)
            raise GuardaBordaContinua(
                'decisao_continua_dentro_da_guarda_borda')
        return await aplicar_staging(reserva)

    return aplicar


def segundos_ate_borda(agora, duracao_s=DURACAO_BORDA_S):
    """Segundos ate a proxima borda M15 (grade epoch)."""
    return duracao_s - (float(agora) % duracao_s)


def dentro_da_guarda_borda(agora, guard_s=GUARD_BORDA_PADRAO_S,
                           duracao_s=DURACAO_BORDA_S):
    """True dentro de [borda-guard, borda+guard]: o continuo espera
    o pipeline/dispatch da borda terminar antes de analisar."""
    ate = segundos_ate_borda(agora, duracao_s)
    desde = duracao_s - ate
    return ate <= guard_s or desde <= guard_s


async def loop_continuo(escalonador, *, analisar, gate, aplicar,
                        parar, agora=None, dormir=None, log=None,
                        guard_borda_s=GUARD_BORDA_PADRAO_S,
                        max_rodadas=None, plano_provider=None,
                        registrar_sombra=None, **rodada_kw):
    """Loop do scheduler no runner: rodada fora da borda, dorme ate
    o proximo vencimento (fatiado para o stop responder), HALT/PAUSAR
    (gate) barra ANTES de analisar (sem gastar cota), erro de rodada
    e isolado e logado por classe (nunca derruba o runner, nunca
    vaza segredo). plano_provider() (opcional) e relido a CADA
    rodada e devolve as protecoes dinamicas do dispatch da borda
    (ativos abertos, regra20, Kelly, calibrada, limite): decisao
    continua despacha com as protecoes do instante, nao as do boot.
    Retorna contadores auditaveis."""
    agora = agora or time.time
    dormir = dormir or asyncio.sleep
    contadores = {'rodadas': 0, 'analisados': 0, 'despachos': 0,
                  'adiados_cota': 0, 'erros': 0, 'barrado_gate': 0,
                  'barrado_guarda_borda': 0}

    def _log(**kw):
        if log is not None:
            try:
                log(**kw)
            except Exception as exc:
                # Log quebrado nunca derruba o loop; conta o fallback.
                saude_fontes.fallback('analise_continua_runner_log', exc)

    while not parar():
        if max_rodadas is not None \
                and contadores['rodadas'] >= max_rodadas:
            break
        t = agora()
        if dentro_da_guarda_borda(t, guard_borda_s):
            contadores['barrado_guarda_borda'] += 1
            espera = min(segundos_ate_borda(t) + guard_borda_s, 30.0)
            await dormir(max(0.05, espera))
            continue
        motivo = gate()
        if motivo is not None:
            # HALT/PAUSAR/limite: nao analisa, nao gasta cota.
            contadores['barrado_gate'] += 1
            _log(gate_reason='analise_continua_barrada_gate',
                 gate_erro=str(motivo)[:80])
            await dormir(5.0)
            continue
        try:
            kw = dict(rodada_kw)
            if plano_provider is not None:
                kw.update(plano_provider() or {})
            out = await rodada_continua(
                escalonador, analisar=analisar, gate=gate,
                aplicar=aplicar,
                registrar_sombra=registrar_sombra, **kw)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # isolamento: runner nunca cai
            contadores['erros'] += 1
            _log(gate_reason='analise_continua_erro_rodada',
                 gate_erro=type(exc).__name__)
            await dormir(5.0)
            continue
        contadores['rodadas'] += 1
        contadores['analisados'] += len(out['analisados'])
        contadores['despachos'] += len(out['despachos'])
        contadores['adiados_cota'] += len(out['adiados_cota'])
        contadores['erros'] += len(out['erros'])
        # Bug 9: adiado por cota e erro por par nao podem sumir do
        # log. Sem isto, rodada vazia por cota esgotada era
        # indistinguivel de rodada sem par devido, e o continuo
        # ficou morto em silencio com agentes sem votar.
        _log(gate_reason='analise_continua_rodada',
             pares=list(out['analisados']),
             executadas=len(out['despachos']),
             adiados_cota=list(out['adiados_cota']),
             erros_rodada=list(out['erros']),
             sem_candidato=list(out['sem_candidato']))
        espera = escalonador.proximo_vencimento() - agora()
        # Sono fatiado (<=5s): stop/HALT respondem rapido; vencimento
        # no passado = rodada imediata seguinte, sem giro quente
        # porque devidos() vazio so volta apos o sono minimo.
        await dormir(min(max(espera, 0.05), 5.0))
    return contadores
