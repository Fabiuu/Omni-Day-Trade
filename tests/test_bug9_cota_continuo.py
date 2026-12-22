"""Bug 9 (reaberto em campo): rodadas do continuo com 0 pares e
agentes sem votar fora da borda.

Causa provada no log de campo: a cota do scheduler estava presa
num unico modelo medido (o ultimo elo da cadeia de provedores) e
cada analise cobrava a estimativa flat de tokens no medidor
compartilhado, em dobro com o registro real de cada chamada.
Esgotado o teto diario desse modelo, toda rodada adiava por cota
em silencio (o log da rodada nao carregava adiados/erros) e
nenhum par era analisado, mesmo com as demais rotas livres.

Correcao provada aqui: reserva na primeira chave medida com cota,
sem cobranca flat no medidor compartilhado, e log da rodada com
adiados/erros/sem candidato. Fail-closed preservado: sem cota em
nenhuma chave, adia; chave sem limite conhecido nao agenda.
"""
import pytest

from engine.agents.medidor_cota import MedidorCota, limites_cadeia
from engine.application.analise_continua import (
    EscalonadorContinuo, rodada_continua)
from engine.application.analise_continua_runner import loop_continuo

REF = 'qwen/qwen3.8-27b'
ALT = 'openai/gpt-oss-20b'


class Relogio:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def _medidor(rel):
    # Limites medidos reais (tpd 200k, margem 0.95 -> 190k uteis).
    return MedidorCota(clock=rel)


def _esgota_ref(med):
    # Reproduz o campo: teto diario do modelo de referencia cheio
    # a ponto de nao comportar mais uma estimativa de 1000.
    med.registra(REF, 189_800)
    ok, motivo = med.pode_reserva(REF, 1000)
    assert not ok and motivo == 'tpd'


def _escalonador(rel, med, **kw):
    base = dict(medidor=med, provedor='groq', modelo=REF,
                tokens_est=1000, simbolos=['frxEURUSD'],
                clock=rel, chave_cota_override=REF,
                chaves_cota=[REF] + [c for c in med.chaves()
                                     if c != REF],
                registrar_tokens_est=False)
    base.update(kw)
    return EscalonadorContinuo(**base)


async def test_modelo_referencia_esgotado_nao_para_agentes():
    rel = Relogio()
    med = _medidor(rel)
    _esgota_ref(med)
    esc = _escalonador(rel, med)
    analisados = []

    async def analisar(symbol):
        analisados.append(symbol)
        return None

    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None,
                                aplicar=lambda r: None)
    assert out['analisados'] == ['frxEURUSD']
    assert out['adiados_cota'] == []
    assert analisados == ['frxEURUSD']


async def test_sem_cobranca_flat_no_medidor_compartilhado():
    rel = Relogio()
    med = _medidor(rel)
    esc = _escalonador(rel, med)
    antes = {c: med.uso(c)[:2] for c in med.chaves()}

    async def analisar(symbol):
        return None

    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None,
                                aplicar=lambda r: None)
    assert out['analisados'] == ['frxEURUSD']
    # Confirmar so libera a reserva: quem registra token real e a
    # chamada LLM no ato; nada de estimativa flat em dobro.
    assert {c: med.uso(c)[:2] for c in med.chaves()} == antes


async def test_medidor_proprio_segue_cobrando_estimativa():
    rel = Relogio()
    med = MedidorCota(limites_cadeia(), clock=rel)
    esc = _escalonador(
        rel, med, chave_cota_override='groq/' + REF,
        chaves_cota=['groq/' + REF], registrar_tokens_est=True)

    async def analisar(symbol):
        return None

    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None,
                                aplicar=lambda r: None)
    assert out['analisados'] == ['frxEURUSD']
    assert med.uso('groq/' + REF)[:2] == (1, 1000)


async def test_tokens_reportados_registram_na_chave_reservada():
    rel = Relogio()
    med = _medidor(rel)
    _esgota_ref(med)
    esc = _escalonador(rel, med)

    async def analisar(symbol):
        return {'candidato': None, 'tokens': 321}

    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None,
                                aplicar=lambda r: None)
    assert out['analisados'] == ['frxEURUSD']
    # Reserva caiu na primeira chave livre (ordem de chaves()).
    livre = [c for c in esc.chaves_cota if c != REF][0]
    assert med.uso(livre)[:2] == (1, 321)
    assert med.uso(REF)[1] == 189_800


async def test_sem_cota_em_nenhuma_chave_adia_fail_closed():
    rel = Relogio()
    med = _medidor(rel)
    for chave in med.chaves():
        med.registra(chave, 189_800)
    esc = _escalonador(rel, med)
    chamou = []

    async def analisar(symbol):
        chamou.append(symbol)
        return None

    out = await rodada_continua(esc, analisar=analisar,
                                gate=lambda: None,
                                aplicar=lambda r: None)
    assert out['analisados'] == [] and chamou == []
    assert out['adiados_cota'] == [
        {'symbol': 'frxEURUSD', 'motivo': 'tpd'}]


def test_chave_sem_limite_conhecido_nao_agenda():
    rel = Relogio()
    med = _medidor(rel)
    with pytest.raises(ValueError, match='cota_nao_configurada'):
        _escalonador(rel, med, chaves_cota=[REF, 'modelo/sem-limite'])
    with pytest.raises(ValueError, match='cota_nao_configurada'):
        _escalonador(rel, med, chaves_cota=[])
    with pytest.raises(ValueError, match='cota_nao_configurada'):
        _escalonador(rel, med, chaves_cota=[REF, REF])


async def test_log_da_rodada_carrega_adiados_e_erros():
    rel = Relogio()
    med = _medidor(rel)
    for chave in med.chaves():
        med.registra(chave, 189_800)
    esc = _escalonador(rel, med)
    linhas = []

    async def analisar(symbol):
        return None

    async def dormir(_s):
        rel.t += 400.0

    cont = await loop_continuo(
        esc, analisar=analisar, gate=lambda: None,
        aplicar=lambda r: None, parar=lambda: False,
        agora=rel, dormir=dormir, log=lambda **kw: linhas.append(kw),
        guard_borda_s=0.001, max_rodadas=1)
    assert cont['rodadas'] == 1 and cont['adiados_cota'] == 1
    rodada = [l for l in linhas
              if l.get('gate_reason') == 'analise_continua_rodada']
    assert len(rodada) == 1
    assert rodada[0]['pares'] == []
    assert rodada[0]['adiados_cota'] == [
        {'symbol': 'frxEURUSD', 'motivo': 'tpd'}]
    assert rodada[0]['erros_rodada'] == []
    assert rodada[0]['sem_candidato'] == []


def test_medidor_chaves_so_modelos_medidos():
    rel = Relogio()
    med = _medidor(rel)
    assert med.chaves() == sorted(med.chaves())
    assert REF in med.chaves() and ALT in med.chaves()
