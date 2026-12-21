"""Frente 2: analise continua fora da borda.

Prova com relogio simulado e cota injetada: escalonamento dos 25
pares sem rajada, cache cortando re-analise/cota, cota da cadeia
inteira adiando (nunca descartando nem analisando sem cota),
decisao fora da borda comprando pelo mesmo dispatch com
idempotencia por decisao, e protecoes intactas (stake, limite
diario, HALT via gate, sintetico recusado).
"""
import pytest

from engine.agents.medidor_cota import MedidorCota, limites_cadeia
from engine.application.analise_continua import (
    EscalonadorContinuo, rodada_continua)
from engine.application.dispatch_multi_ciclo import (
    RegistroDecisoes, executar_decisao_continua_async)
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112


class Relogio:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def _medidor(rel, provedor='nvidia', modelo='m1', **lim):
    base = {'rpd': 10000, 'tpd': 10_000_000, 'tpm': 1_000_000}
    base.update(lim)
    return MedidorCota(limites_cadeia({provedor: {modelo: base}}),
                       clock=rel)


def _escalonador(rel, medidor=None, **kw):
    return EscalonadorContinuo(
        medidor=medidor or _medidor(rel), provedor='nvidia',
        modelo='m1', tokens_est=500, clock=rel, **kw)


def _candidato(symbol, confianca=0.8, direction='CALL'):
    return {'symbol': symbol, 'direction': direction,
            'confianca': confianca}


# ---- escalonamento (do zero) ----

def test_universo_25_escalonado_sem_rajada():
    rel = Relogio()
    esc = _escalonador(rel, intervalo_s=300.0)
    assert len(esc.simbolos) == 25
    assert set(esc.simbolos) == set(FOREX_UNIVERSE_20261112)
    # No instante inicial so o 1o par vence; nada de rajada de 25.
    assert esc.devidos() == [esc.simbolos[0]]
    # Ao longo do intervalo todos vencem, espalhados (1 a cada 12 s).
    rel.t += 12.0
    assert esc.devidos() == esc.simbolos[:2]
    rel.t += 300.0
    assert esc.devidos() == esc.simbolos


def test_reanalise_revence_apos_intervalo():
    rel = Relogio()
    esc = _escalonador(rel, intervalo_s=300.0, cache_ttl_s=60.0)
    esc.registrar_resultado('frxEURUSD', None)
    assert 'frxEURUSD' not in esc.devidos()
    rel.t += 299.0
    assert 'frxEURUSD' not in esc.devidos()
    rel.t += 1.0
    assert 'frxEURUSD' in esc.devidos()


def test_sintetico_e_fora_do_universo_recusados():
    rel = Relogio()
    for simbolos in (['R_100'], ['frxXXXYYY'], []):
        with pytest.raises(ValueError):
            _escalonador(rel, simbolos=simbolos)


# ---- cache (do zero) ----

async def test_cache_fresco_nao_reanalisa_nem_gasta_cota():
    rel = Relogio()
    med = _medidor(rel)
    esc = _escalonador(rel, med, simbolos=['frxEURUSD'],
                       intervalo_s=100.0, cache_ttl_s=1000.0)
    chamadas = []

    async def analisar(symbol):
        chamadas.append(symbol)
        return None

    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None,
                                aplicar=lambda r: None)
    assert out['analisados'] == ['frxEURUSD']
    uso1 = med.uso('nvidia/m1')[:2]  # req/tok 24h (1min decai)
    # Vence de novo pelo intervalo, mas o cache segue fresco.
    rel.t += 200.0
    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None,
                                aplicar=lambda r: None)
    assert out['analisados'] == [] and chamadas == ['frxEURUSD']
    assert med.uso('nvidia/m1')[:2] == uso1
    # TTL expirado: re-analisa e gasta cota de novo.
    rel.t += 1000.0
    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None,
                                aplicar=lambda r: None)
    assert out['analisados'] == ['frxEURUSD']
    assert med.uso('nvidia/m1')[0] == uso1[0] + 1


# ---- cota da cadeia (completado: nao so o provedor medido) ----

def test_limites_cadeia_todos_provedores_e_fail_closed():
    lim = limites_cadeia({
        'nvidia': {'a': {'rpd': 10}},
        'gemini': {'b': {'tpm': 100}},
        'openrouter': {'c': {'tpd': 1000}},
        'groq': {'d': {'rpd': 5, 'tpm': 50}},
    })
    assert set(lim) == {'nvidia/a', 'gemini/b', 'openrouter/c',
                        'groq/d'}
    # Sem config: so os limites medidos, sob o provedor deles.
    assert all(k.startswith('groq/') for k in limites_cadeia())
    for ruim in ({'outro': {'a': {'rpd': 1}}},
                 {'nvidia': {'a': {'rpm': 1}}},
                 {'nvidia': {'a': {'rpd': 0}}},
                 {'nvidia': {}}):
        with pytest.raises(ValueError):
            limites_cadeia(ruim)


def test_sem_cota_declarada_nao_agenda():
    rel = Relogio()
    med = MedidorCota(limites_cadeia(), clock=rel)  # so groq medido
    with pytest.raises(ValueError, match='cota_nao_configurada'):
        EscalonadorContinuo(medidor=med, provedor='nvidia',
                            modelo='m1', tokens_est=500, clock=rel)


async def test_cota_estourada_adia_e_depois_analisa():
    rel = Relogio()
    # TPM comporta 1 analise de 500 tokens por minuto (margem 0.95).
    med = _medidor(rel, tpm=1000)
    esc = _escalonador(rel, med, simbolos=['frxEURUSD', 'frxGBPUSD'],
                       intervalo_s=300.0, retry_cota_s=60.0)
    rel.t += 300.0  # os dois devidos
    analisados = []

    async def analisar(symbol):
        analisados.append(symbol)
        return None

    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None,
                                aplicar=lambda r: None)
    assert out['analisados'] == ['frxEURUSD']
    assert out['adiados_cota'] == [
        {'symbol': 'frxGBPUSD', 'motivo': 'tpm'}]
    # Adiado nao some: vencido de novo apos retry + janela do minuto.
    rel.t += 61.0
    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None,
                                aplicar=lambda r: None)
    assert out['analisados'] == ['frxGBPUSD']
    assert analisados == ['frxEURUSD', 'frxGBPUSD']


# ---- decisao fora da borda, mesmo dispatch (completado) ----

async def test_decisao_fora_da_borda_compra_na_hora():
    rel = Relogio(1_000_123.0)  # instante qualquer, nao borda M15
    assert int(rel.t) % 900 != 0
    esc = _escalonador(rel, simbolos=['frxEURUSD'])
    aplicadas = []

    async def analisar(symbol):
        return _candidato(symbol)

    async def aplicar(reserva):
        aplicadas.append(reserva)

    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None, aplicar=aplicar)
    assert len(aplicadas) == 1
    despacho = out['despachos'][0]
    assert despacho['duplicada'] is False
    # proposal_id carrega a decisao, nao o ciclo da borda.
    assert aplicadas[0]['proposal_id'] == (
        despacho['decision_id'] + ':frxEURUSD')
    assert aplicadas[0]['stake'] > 0


async def test_idempotencia_por_decisao_e_empilha_decisao_nova():
    registro = RegistroDecisoes()
    aplicadas = []

    async def aplicar(reserva):
        aplicadas.append(reserva['proposal_id'])

    cand = [_candidato('frxEURUSD')]
    out1 = await executar_decisao_continua_async(
        cand, [], decision_id='cont-1-frxEURUSD', registro=registro,
        calibrada=True, gate=lambda: None, aplicar=aplicar)
    # Replay da MESMA decisao: nao chama gate/aplicador de novo.
    out2 = await executar_decisao_continua_async(
        cand, [], decision_id='cont-1-frxEURUSD', registro=registro,
        calibrada=True, gate=lambda: None, aplicar=aplicar)
    assert out1['duplicada'] is False and out2['duplicada'] is True
    assert aplicadas == ['cont-1-frxEURUSD:frxEURUSD']
    # Decisao NOVA no mesmo par/direcao empilha (sem teto).
    out3 = await executar_decisao_continua_async(
        cand, [{'symbol': 'frxEURUSD', 'direction': 'CALL'}],
        decision_id='cont-2-frxEURUSD', registro=registro,
        calibrada=True, gate=lambda: None, aplicar=aplicar)
    assert out3['duplicada'] is False
    assert aplicadas[-1] == 'cont-2-frxEURUSD:frxEURUSD'
    assert len(aplicadas) == 2


async def test_decisao_barrada_pelo_halt_nao_recompra_no_replay():
    registro = RegistroDecisoes()
    aplicadas = []

    async def aplicar(reserva):
        aplicadas.append(reserva)

    out = await executar_decisao_continua_async(
        [_candidato('frxEURUSD')], [], decision_id='cont-halt',
        registro=registro, calibrada=True,
        gate=lambda: 'halt_sistema', aplicar=aplicar)
    assert aplicadas == []
    assert out['execucao']['bloqueadas'][0]['motivo'] == 'halt_sistema'
    # Mesmo com o gate liberado depois, a mesma decisao nao re-tenta.
    out = await executar_decisao_continua_async(
        [_candidato('frxEURUSD')], [], decision_id='cont-halt',
        registro=registro, calibrada=True, gate=lambda: None,
        aplicar=aplicar)
    assert out['duplicada'] is True and aplicadas == []


# ---- protecoes intactas ----

async def test_limite_diario_clampa_stake_no_dispatch_continuo():
    aplicadas = []

    async def aplicar(reserva):
        aplicadas.append(reserva)

    out = await executar_decisao_continua_async(
        [_candidato('frxEURUSD', confianca=0.95)], [],
        decision_id='cont-limite', registro=RegistroDecisoes(),
        calibrada=True, gate=lambda: None, aplicar=aplicar,
        limite_diario_usd=10.0, perda_acumulada_usd=9.5)
    assert len(aplicadas) == 1
    assert aplicadas[0]['stake'] == pytest.approx(0.5)
    assert 'stake_clamp_limite_diario' in out['plano'][0]['motivos']


async def test_sintetico_nao_chega_a_reserva_continua():
    aplicadas = []

    async def aplicar(reserva):
        aplicadas.append(reserva)

    out = await executar_decisao_continua_async(
        [{'symbol': 'R_100', 'direction': 'CALL', 'confianca': 0.99}],
        [], decision_id='cont-sint', registro=RegistroDecisoes(),
        calibrada=True, gate=lambda: None, aplicar=aplicar)
    assert aplicadas == [] and out['reservas'] == []
    assert out['recusados'][0]['motivo'] == 'sintetico_proibido'


async def test_erro_de_analise_isola_par_e_libera_cota():
    rel = Relogio()
    med = _medidor(rel, tpm=1000)
    esc = _escalonador(rel, med, simbolos=['frxEURUSD', 'frxGBPUSD'],
                       intervalo_s=300.0, retry_cota_s=60.0)
    rel.t += 300.0

    async def analisar(symbol):
        if symbol == 'frxEURUSD':
            raise RuntimeError('provedor fora')
        return None

    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None,
                                aplicar=lambda r: None)
    assert out['erros'] == [{'symbol': 'frxEURUSD',
                             'motivo': 'RuntimeError'}]
    # Reserva liberada: o outro par analisou na mesma rodada.
    assert out['analisados'] == ['frxGBPUSD']


async def test_candidato_de_outro_par_recusado_sem_dispatch():
    rel = Relogio()
    esc = _escalonador(rel, simbolos=['frxEURUSD'])
    aplicadas = []

    async def analisar(symbol):
        return _candidato('frxGBPUSD')

    out = await rodada_continua(
        esc, analisar=analisar, gate=lambda: None,
        aplicar=lambda r: aplicadas.append(r))
    assert aplicadas == [] and out['despachos'] == []
    assert out['erros'] == [{'symbol': 'frxEURUSD',
                             'motivo': 'candidato_de_outro_par'}]
