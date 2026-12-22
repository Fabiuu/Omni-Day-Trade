"""Analise continua fora da borda (frente 2): scheduler escalonado
com cache e cota (rate-aware) sobre o universo de 25 pares.

Mapa da auditoria desta frente:
- JA EXISTIA: universo canonico de 25 pares forex (sintetico
  recusado), sem teto de posicoes/par/direcao, coleta e votacao
  paralelas da borda, dispatch multi-par com plano/cadeia do stake/
  limite diario/gate por contrato, medidor de cota local.
- COMPLETADO: decisao fora da borda pelo MESMO dispatch com
  idempotencia por decisao (dispatch_multi_ciclo) e cota da cadeia
  inteira de provedores (medidor_cota.limites_cadeia), nao so do
  provedor com limite medido.
- DO ZERO (este modulo): o scheduler continuo. Nao havia nada
  agendando analise entre bordas; a decisao so nascia na borda M15.

Como funciona:
- Escalonado: cada par tem vencimento proprio, espalhado de forma
  uniforme pelo intervalo (par i vence em inicio + i*intervalo/N);
  nao ha rajada de 25 analises no mesmo instante nem espera pela
  proxima borda. Analisado, o par revence intervalo_s depois.
- Cache: resultado da analise fica cacheado por cache_ttl_s; par
  devido com cache fresco nao re-analisa nem gasta cota (o
  vencimento desliza para o fim do TTL). Cache fresco nunca
  re-despacha: decisao ja tomada nao vira compra repetida.
- Rate-aware: antes de analisar, reserva cota no MedidorCota
  (pode_reserva/reserva) na chave provedor/modelo configurada; sem
  cota, o par e ADIADO retry_s (nunca descartado, nunca analisa sem
  cota). Medidor sem limite declarado para a chave = erro de
  configuracao na construcao (fail-closed), nao cota infinita.
- Decisao: candidato da analise despacha NA HORA, fora da borda,
  pelo mesmo dispatch (executar_decisao_continua_async): plano,
  cadeia do stake, limite diario, gate com PAUSAR/HALT re-lido
  antes de cada contrato e sombra registrada antes da reserva sao
  os de sempre. Este modulo nao compra, nao abre socket e nao sabe
  DEMO/REAL: gate e aplicador sao injetados pelo runner (DEMO no
  desenvolvimento; a conta so entra no aplicador).

Puro e com relogio injetavel: sem IO, sem sleep; quem chama dorme
ate proximo_vencimento() e chama rodada_continua() de novo.
"""
import math
import time

from engine.agents.medidor_cota import chave_cota
from engine.application.dispatch_multi_ciclo import (
    RegistroDecisoes, executar_decisao_continua_async)
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112

# Defaults de agendamento (configuraveis): cada par re-analisado a
# cada 5 min, espalhado pelos 25 pares = 1 analise a cada ~12 s em
# regime, ordem de grandeza que a cota gratuita comporta com cache;
# TTL um pouco menor que o intervalo para o cache cortar rajada/
# rodada repetida sem atrasar a re-analise de regime.
INTERVALO_PADRAO_S = 300.0
CACHE_TTL_PADRAO_S = 240.0
RETRY_COTA_PADRAO_S = 60.0


def _positivo(nome, valor):
    if type(valor) not in (int, float) or isinstance(valor, bool) \
            or not math.isfinite(valor) or valor <= 0:
        raise ValueError(nome + '_invalido')
    return float(valor)


class EscalonadorContinuo:
    """Agenda escalonada + cache + cota. Nao analisa nem compra."""

    def __init__(self, *, medidor, provedor, modelo, tokens_est,
                 simbolos=None, intervalo_s=INTERVALO_PADRAO_S,
                 cache_ttl_s=CACHE_TTL_PADRAO_S,
                 retry_cota_s=RETRY_COTA_PADRAO_S, clock=None,
                 chave_cota_override=None, chaves_cota=None,
                 registrar_tokens_est=True):
        if simbolos is None:
            simbolos = sorted(FOREX_UNIVERSE_20261112)
        simbolos = list(simbolos)
        if not simbolos or len(set(simbolos)) != len(simbolos) \
                or any(s not in FOREX_UNIVERSE_20261112
                       for s in simbolos):
            # Sintetico/fora do universo: fail-closed, como no plano.
            raise ValueError('simbolos_fora_do_universo')
        # COMPLETADO (ligacao no runner): o medidor compartilhado do
        # runner indexa limites medidos pelo modelo puro (sem prefixo
        # provedor/); override permite reservar na MESMA contagem do
        # processo em vez de um medidor paralelo. Sem override, a
        # chave canonica provedor/modelo da cadeia.
        self._chave = (chave_cota_override
                       if type(chave_cota_override) is str
                       and chave_cota_override
                       else chave_cota(provedor, modelo))
        # Bug 9: a cota do continuo NAO pode ficar presa num unico
        # modelo. A votacao roda na cadeia inteira de provedores e
        # o modelo de referencia e so o ultimo elo medido; com ele
        # esgotado, toda rodada adiava em silencio e nenhum agente
        # votava fora da borda, mesmo com as demais rotas livres.
        # chaves_cota lista as chaves medidas em ordem de
        # preferencia: reserva na primeira com cota; sem cota em
        # nenhuma, adia (fail-closed, como antes). Chave sem limite
        # conhecido na lista = erro de configuracao, nao cota
        # infinita.
        if chaves_cota is None:
            chaves = [self._chave]
        else:
            chaves = list(chaves_cota)
            if not chaves or len(set(chaves)) != len(chaves) \
                    or any(type(c) is not str or not c
                           for c in chaves):
                raise ValueError('cota_nao_configurada')
        if medidor is None or any(not medidor.conhece(c)
                                  for c in chaves):
            raise ValueError('cota_nao_configurada')
        self._chaves = chaves
        self._res_chave = {}
        # Bug 9: com medidor COMPARTILHADO, cada chamada real ja
        # registra os tokens reais no ato da chamada; cobrar tambem
        # a estimativa flat por analise contava em dobro e no
        # provedor errado (a analise usa a cadeia inteira). Nesse
        # modo confirmar so libera a reserva (tokens reportados
        # pela analise, quando houver, seguem registrados). Com
        # medidor proprio do scheduler, a estimativa e a unica
        # contagem e continua cobrada (padrao).
        self._registrar_est = bool(registrar_tokens_est)
        if type(tokens_est) is not int or tokens_est <= 0:
            raise ValueError('tokens_est_invalido')
        self._medidor = medidor
        self._tokens_est = tokens_est
        self._intervalo = _positivo('intervalo_s', intervalo_s)
        self._ttl = _positivo('cache_ttl_s', cache_ttl_s)
        self._retry = _positivo('retry_cota_s', retry_cota_s)
        self._clock = clock or time.time
        self.simbolos = simbolos
        self.registro = RegistroDecisoes()
        self._seq = 0
        inicio = self._clock()
        passo = self._intervalo / len(simbolos)
        self._vence = {s: inicio + i * passo
                       for i, s in enumerate(simbolos)}
        self._cache = {}  # symbol -> (t_analise, candidato|None)

    @property
    def retry_cota_s(self):
        return self._retry

    # ---- agenda/cache ----
    def cache_fresco(self, symbol, agora=None):
        entrada = self._cache.get(symbol)
        if entrada is None:
            return False
        agora = self._clock() if agora is None else agora
        return agora - entrada[0] < self._ttl

    def devidos(self, agora=None):
        """Pares vencidos e sem cache fresco, na ordem do universo."""
        agora = self._clock() if agora is None else agora
        return [s for s in self.simbolos
                if self._vence[s] <= agora
                and not self.cache_fresco(s, agora)]

    def proximo_vencimento(self):
        """Instante do proximo vencimento (para o runner dormir)."""
        return min(self._vence.values())

    def adiar(self, symbol, segundos, agora=None):
        agora = self._clock() if agora is None else agora
        self._vence[symbol] = agora + _positivo('adiamento', segundos)

    def registrar_resultado(self, symbol, candidato, agora=None):
        """Cacheia o resultado e agenda a proxima analise do par."""
        agora = self._clock() if agora is None else agora
        self._cache[symbol] = (agora, candidato)
        self._vence[symbol] = agora + self._intervalo

    def resultado_cacheado(self, symbol):
        entrada = self._cache.get(symbol)
        return entrada[1] if entrada is not None else None

    # ---- cota ----
    @property
    def chaves_cota(self):
        return list(self._chaves)

    def reservar_cota(self):
        """(rid, None) reservado na primeira chave com cota;
        (None, motivo) sem cota em nenhuma agora."""
        motivo = None
        for chave in self._chaves:
            ok, mot = self._medidor.pode_reserva(chave,
                                                 self._tokens_est)
            if ok:
                rid = self._medidor.reserva(chave, self._tokens_est)
                self._res_chave[rid] = chave
                return rid, None
            if motivo is None:
                motivo = mot
        return None, motivo or 'cota'

    def confirmar_cota(self, rid, tokens=None):
        chave = self._res_chave.pop(rid, self._chave)
        self._medidor.libera(rid)
        if tokens is not None:
            self._medidor.registra(chave, max(0, int(tokens)))
        elif self._registrar_est:
            self._medidor.registra(chave, self._tokens_est)

    def liberar_cota(self, rid):
        self._res_chave.pop(rid, None)
        self._medidor.libera(rid)

    # ---- decisao ----
    def nova_decisao(self, symbol, agora=None):
        """decision_id unico por analise que decide (idempotencia)."""
        agora = self._clock() if agora is None else agora
        self._seq += 1
        return 'cont-%d-%d-%s' % (int(agora), self._seq, symbol)


async def rodada_continua(escalonador, *, analisar, gate, aplicar,
                          ativos=(), calibrada=False,
                          registrar_sombra=None, **plano_kw):
    """Uma rodada: analisa os pares devidos e despacha na hora.

    analisar(symbol) async -> candidato {'symbol','direction',
    'confianca',...} | {'candidato': ..., 'tokens': N} | None.
    Candidato de outro par que nao o analisado e recusado
    (fail-closed, sem dispatch). Erro de analise isola o par (adia
    e segue), libera a reserva de cota e nao derruba a rodada.
    plano_kw vai para o dispatch (limite_diario_usd,
    perda_acumulada_usd, reservado_usd, regra20_ativa, ...): stake,
    limite e HALT/PAUSAR sao as protecoes de sempre, sem afrouxar.

    Retorna {'analisados', 'despachos', 'adiados_cota',
    'sem_candidato', 'erros'} com motivos auditaveis por par."""
    if not callable(analisar) or not callable(gate) \
            or not callable(aplicar):
        raise ValueError('analisar_gate_aplicar_obrigatorios')
    saida = {'analisados': [], 'despachos': [], 'adiados_cota': [],
             'sem_candidato': [], 'erros': []}
    for symbol in escalonador.devidos():
        rid, motivo = escalonador.reservar_cota()
        if rid is None:
            escalonador.adiar(symbol, escalonador.retry_cota_s)
            saida['adiados_cota'].append(
                {'symbol': symbol, 'motivo': motivo})
            continue
        try:
            bruto = await analisar(symbol)
        except Exception as exc:  # isolamento por par
            escalonador.liberar_cota(rid)
            escalonador.adiar(symbol, escalonador.retry_cota_s)
            saida['erros'].append({'symbol': symbol,
                                   'motivo': type(exc).__name__})
            continue
        candidato, tokens = bruto, None
        if type(bruto) is dict and 'candidato' in bruto:
            candidato, tokens = bruto['candidato'], bruto.get('tokens')
        escalonador.confirmar_cota(rid, tokens)
        saida['analisados'].append(symbol)
        if candidato is None:
            escalonador.registrar_resultado(symbol, None)
            saida['sem_candidato'].append(symbol)
            continue
        if type(candidato) is not dict \
                or candidato.get('symbol') != symbol:
            escalonador.registrar_resultado(symbol, None)
            saida['erros'].append({'symbol': symbol,
                                   'motivo': 'candidato_de_outro_par'})
            continue
        escalonador.registrar_resultado(symbol, candidato)
        despacho = await executar_decisao_continua_async(
            [candidato], list(ativos),
            decision_id=escalonador.nova_decisao(symbol),
            registro=escalonador.registro, calibrada=calibrada,
            gate=gate, aplicar=aplicar,
            registrar_sombra=registrar_sombra, **plano_kw)
        saida['despachos'].append(despacho)
    return saida
