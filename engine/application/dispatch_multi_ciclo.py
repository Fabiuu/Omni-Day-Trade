"""Orquestrador do ciclo multi-par (ligacao 3B, default-OFF via
ODT_MULTI_PAR): o UNICO ponto de composicao que o dispatch chama por
borda quando a flag esta ligada. Cadeia por borda:

  candidatos da borda -> plano_borda (item 11: com a coleta
  pre-staging payout/duration_s, prioridade = EV do contrato 15min
  e duvida recusa so o candidato, sem trocar symbol/direction do
  pacote staged/evidence binding; seleciona + cadeia do stake,
  cascata do limite diario) -> reservas_do_plano (cycle_id+symbol)
  -> executar_reservas (gate hotfix 4 re-lido ANTES DE CADA
  CONTRATO; PAUSAR entre a 1a e a 2a compra barra so as seguintes)
  -> sombras registradas via callback (sombra_estado), NUNCA
  reservadas (regra 20).

Pura, sem IO: gate, aplicador e registro de sombra sao injetados. O
aplicador real e o caminho atomico de hoje POR CONTRATO (decision ->
intent -> buy numa tx, kernel default-OFF); aqui nada abre socket,
reserva ou compra. UM caminho de decisao DEMO/REAL (15:26) - a conta
so entra no aplicador injetado.
"""
from engine.data.multi_par_politica import MAX_PARES_BORDA
from engine.data.plano_borda import plano_borda
from engine.application.reserva_plano import reservas_do_plano
from engine.application.execucao_plano import executar_reservas


def executar_borda(candidatos, ativos, *, cycle_id, calibrada, gate,
                   aplicar, registrar_sombra=None, kelly_apto=False,
                   saldo=None, mult_streak=1.0, limite_diario_usd=None,
                   perda_acumulada_usd=0.0, reservado_usd=0.0,
                   max_pares=MAX_PARES_BORDA, regra20_ativa=False):
    """Retorna {'plano', 'reservas', 'execucao', 'recusados'}.
    registrar_sombra(entrada) e chamado UMA vez por plano em sombra
    ANTES de qualquer reserva (registro primeiro, dinheiro depois)."""
    if type(cycle_id) is not str or not cycle_id:
        raise ValueError('cycle_id_invalido')
    plano = plano_borda(candidatos, ativos, calibrada=calibrada,
                        kelly_apto=kelly_apto, saldo=saldo,
                        mult_streak=mult_streak,
                        limite_diario_usd=limite_diario_usd,
                        perda_acumulada_usd=perda_acumulada_usd,
                        reservado_usd=reservado_usd, max_pares=max_pares,
                        regra20_ativa=regra20_ativa)
    prep = reservas_do_plano(plano['planos'], cycle_id=cycle_id)
    sombras = [dict(s, cycle_id=cycle_id) for s in prep['sombras']]
    if registrar_sombra is not None:
        if not callable(registrar_sombra):
            raise ValueError('registrar_sombra_invalido')
        for s in sombras:
            registrar_sombra(s)
    execucao = executar_reservas(prep['reservas'], gate=gate, aplicar=aplicar)
    return {'plano': plano['planos'], 'recusados': plano['recusados'],
            'reservas': prep['reservas'], 'sombras': sombras,
            'execucao': execucao, 'ev_15min': plano.get('ev_15min')}


async def executar_borda_async(candidatos, ativos, *, cycle_id, calibrada,
                               gate, aplicar, registrar_sombra=None,
                               kelly_apto=False, saldo=None, mult_streak=1.0,
                               limite_diario_usd=None,
                               perda_acumulada_usd=0.0, reservado_usd=0.0,
                               max_pares=MAX_PARES_BORDA, em_fases=None,
                               regra20_ativa=False):
    """Variante async de executar_borda (ligacao 3B no runner): mesmo
    plano, mesmas sombras registradas ANTES de qualquer reserva; a
    execucao segue por executar_reservas_async com o aplicador do
    runner (tail de compra por contrato) aguardado um a um, gate
    (PAUSAR + limite diario) re-lido IMEDIATAMENTE ANTES de cada um."""
    from engine.application.execucao_plano import executar_reservas_async
    if type(cycle_id) is not str or not cycle_id:
        raise ValueError('cycle_id_invalido')
    plano = plano_borda(candidatos, ativos, calibrada=calibrada,
                        kelly_apto=kelly_apto, saldo=saldo,
                        mult_streak=mult_streak,
                        limite_diario_usd=limite_diario_usd,
                        perda_acumulada_usd=perda_acumulada_usd,
                        reservado_usd=reservado_usd, max_pares=max_pares,
                        regra20_ativa=regra20_ativa)
    prep = reservas_do_plano(plano['planos'], cycle_id=cycle_id)
    sombras = [dict(s, cycle_id=cycle_id) for s in prep['sombras']]
    if registrar_sombra is not None:
        if not callable(registrar_sombra):
            raise ValueError('registrar_sombra_invalido')
        for s in sombras:
            registrar_sombra(s)
    if em_fases is not None and len(prep['reservas']) > 1:
        from engine.application.borda_fases import executar_em_fases
        execucao = await executar_em_fases(prep['reservas'], gate=gate,
                                           aplicar=aplicar, **em_fases)
    else:
        execucao = await executar_reservas_async(prep['reservas'], gate=gate,
                                                 aplicar=aplicar)
    return {'plano': plano['planos'], 'recusados': plano['recusados'],
            'reservas': prep['reservas'], 'sombras': sombras,
            'execucao': execucao, 'ev_15min': plano.get('ev_15min')}


# COMPLETADO (frente analise continua): a decisao era amarrada a borda
# e a idempotencia era cycle_id+symbol (uma decisao por par por borda).
# Fora da borda, cada analise que decide gera um decision_id proprio e
# a idempotencia passa a ser POR DECISAO: reenviar o mesmo decision_id
# (retry, replay, rodada repetida) nunca compra de novo; uma decisao
# NOVA no mesmo par/direcao empilha normalmente (sem teto). O caminho
# de compra e o MESMO executar_borda_async (plano, cadeia do stake,
# limite diario em cascata, gate re-lido antes de cada contrato com
# PAUSAR/HALT, sombras registradas antes da reserva); so muda a chave:
# cycle_id := decision_id, logo proposal_id = '<decision_id>:<symbol>'.
import re as _re

_DECISION_RE = _re.compile(r'[A-Za-z0-9_.:-]{1,96}')


class RegistroDecisoes:
    """Reivindicacao atomica de decision_id (em memoria, por processo).

    reivindicar() retorna True so na primeira vez. A reivindicacao vem
    ANTES do dispatch (fail-closed): se o processo cair depois de
    reivindicar, a mesma decisao nao re-compra no replay; a protecao
    duravel segue sendo o proposal_id com decision_id no ledger do
    aplicador. Decisao barrada pelo gate (HALT/limite) tambem fica
    reivindicada: nao ha retry da mesma decisao, so analise nova."""

    def __init__(self):
        self._vistas = set()

    def reivindicar(self, decision_id):
        if type(decision_id) is not str \
                or _DECISION_RE.fullmatch(decision_id) is None:
            raise ValueError('decision_id_invalido')
        if decision_id in self._vistas:
            return False
        self._vistas.add(decision_id)
        return True

    def __contains__(self, decision_id):
        return decision_id in self._vistas

    def __len__(self):
        return len(self._vistas)


async def executar_decisao_continua_async(candidatos, ativos, *,
                                          decision_id, registro,
                                          calibrada, gate, aplicar,
                                          registrar_sombra=None,
                                          **plano_kw):
    """Dispatch de uma decisao fora da borda, a qualquer instante.

    Mesmas protecoes do dispatch da borda (stake, limite diario,
    HALT/PAUSAR via gate, sombra antes de reserva, sintetico recusado
    no plano). Retorna a saida de executar_borda_async acrescida de
    {'decision_id', 'duplicada': False}; decision_id ja reivindicado
    retorna {'decision_id', 'duplicada': True, 'reservas': [],
    'execucao': None} sem chamar gate nem aplicador."""
    if not isinstance(registro, RegistroDecisoes):
        raise ValueError('registro_invalido')
    if not registro.reivindicar(decision_id):
        return {'decision_id': decision_id, 'duplicada': True,
                'plano': [], 'recusados': [], 'reservas': [],
                'sombras': [], 'execucao': None, 'ev_15min': None}
    out = await executar_borda_async(
        candidatos, ativos, cycle_id=decision_id, calibrada=calibrada,
        gate=gate, aplicar=aplicar, registrar_sombra=registrar_sombra,
        **plano_kw)
    out['decision_id'] = decision_id
    out['duplicada'] = False
    return out
