"""Frente 2 (empilhada): ligacao da analise continua no runner.

Prova: staging por par fora da borda com TTL/vinculo fail-closed,
merge no staging 3B sem sobrescrever par da borda, loop do scheduler
com guarda fora-da-borda e HALT barrando antes de analisar, aplicador
do staging recusando pacote expirado, flag ligada no perfil do
instalador e OFF por default no codigo, wiring presente no runner.
Sem edge: so fiacao/protecoes.
"""
from pathlib import Path

import pytest

from engine.agents.medidor_cota import MedidorCota, limites_cadeia
from engine.application.analise_continua import EscalonadorContinuo
from engine.application.analise_continua_runner import (
    StagingContinuo, StagingExpirado, aplicar_do_staging,
    dentro_da_guarda_borda, loop_continuo,
    mesclar_staging_na_borda)

ROOT = Path(__file__).resolve().parents[1]
EPOCH = 1_800_000_450.0  # meio da grade M15


class Relogio:
    def __init__(self, t=EPOCH):
        self.t = float(t)

    def __call__(self):
        return self.t


def _candidato(symbol='frxEURUSD', direction='CALL'):
    return {'symbol': symbol, 'direction': direction,
            'confianca': 0.8, 'payout': 1.9, 'duration_s': 900}


def _pk(symbol='frxEURUSD', direction='CALL'):
    return {'symbol': symbol, 'direction': direction,
            'collected': {'records': {}}, 'ratio': 1.9}


def _escalonador(rel, simbolos=('frxEURUSD',)):
    med = MedidorCota(
        limites_cadeia({'nvidia': {'m1': {'rpd': 10000,
                                          'tpd': 10_000_000,
                                          'tpm': 1_000_000}}}),
        clock=rel)
    return EscalonadorContinuo(
        medidor=med, provedor='nvidia', modelo='m1', tokens_est=500,
        simbolos=list(simbolos), clock=rel)


# ---- staging (do zero) ----

def test_staging_ttl_e_vinculo_fail_closed():
    rel = Relogio()
    st = StagingContinuo(ttl_s=60.0, clock=rel)
    st.registrar('frxEURUSD', _candidato(), _pk())
    assert st.obter('frxEURUSD', direction='CALL') is not None
    # Direction divergente nunca despacha o pacote.
    assert st.obter('frxEURUSD', direction='PUT') is None
    rel.t += 60.0
    assert st.obter('frxEURUSD') is None
    assert len(st) == 0  # expirado removido na leitura


def test_staging_recusa_divergente_e_sintetico():
    st = StagingContinuo(clock=Relogio())
    with pytest.raises(ValueError):
        st.registrar('R_100', _candidato('R_100'), _pk('R_100'))
    with pytest.raises(ValueError):
        st.registrar('frxEURUSD', _candidato(direction='PUT'), _pk())
    with pytest.raises(ValueError):
        st.registrar('frxEURUSD', _candidato(),
                     _pk(symbol='frxGBPUSD'))


def test_merge_na_borda_par_da_borda_vence_e_expirado_fora():
    rel = Relogio()
    st = StagingContinuo(ttl_s=60.0, clock=rel)
    st.registrar('frxEURUSD', _candidato(), _pk())
    st.registrar('frxGBPUSD', _candidato('frxGBPUSD'),
                 _pk('frxGBPUSD'))
    aprovados = {'frxEURUSD': {'pk_3b': {'symbol': 'frxEURUSD',
                                         'direction': 'PUT'}}}
    staged = ['frxEURUSD']
    mesclados = mesclar_staging_na_borda(st, aprovados, staged)
    assert mesclados == ['frxGBPUSD']
    # Evidence da borda intacta; continuo consumido sem sobrescrever.
    assert aprovados['frxEURUSD']['pk_3b']['direction'] == 'PUT'
    assert aprovados['frxGBPUSD']['pk_3b']['multi_3b'] is True
    assert aprovados['frxGBPUSD']['pk_3b']['continuo'] is True
    assert staged == ['frxEURUSD', 'frxGBPUSD']
    assert len(st) == 0


# ---- aplicador do staging (dispatch continuo, dry/soak) ----

async def test_aplicar_do_staging_fresco_e_expirado():
    rel = Relogio()
    st = StagingContinuo(ttl_s=60.0, clock=rel)
    aplicados = []

    async def aplicar_pk(pk, reserva):
        aplicados.append((pk['symbol'], reserva['direction']))

    aplicar = aplicar_do_staging(st, aplicar_pk)
    st.registrar('frxEURUSD', _candidato(), _pk())
    await aplicar({'symbol': 'frxEURUSD', 'direction': 'CALL'})
    assert aplicados == [('frxEURUSD', 'CALL')]
    # Consumido: segunda aplicacao da mesma decisao recusa.
    with pytest.raises(StagingExpirado):
        await aplicar({'symbol': 'frxEURUSD', 'direction': 'CALL'})


# ---- loop do scheduler (do zero) ----

def test_guarda_fora_da_borda():
    borda = 1_800_000_900.0
    assert dentro_da_guarda_borda(borda - 50.0, 100.0)
    assert dentro_da_guarda_borda(borda + 50.0, 100.0)
    assert not dentro_da_guarda_borda(borda - 450.0, 100.0)


async def test_loop_halt_barra_antes_de_analisar():
    rel = Relogio()
    esc = _escalonador(rel)
    chamadas = []
    voltas = {'n': 0}

    async def analisar(symbol):
        chamadas.append(symbol)
        return None

    async def dormir(_s):
        rel.t += 5.0
        voltas['n'] += 1

    cont = await loop_continuo(
        esc, analisar=analisar, gate=lambda: 'halt',
        aplicar=lambda r: None, parar=lambda: voltas['n'] >= 3,
        agora=rel, dormir=dormir)
    assert chamadas == []
    assert cont['barrado_gate'] == 3 and cont['rodadas'] == 0


async def test_loop_erro_de_rodada_isolado():
    rel = Relogio()
    esc = _escalonador(rel)
    voltas = {'n': 0}

    async def analisar(symbol):
        raise RuntimeError('boom')

    async def dormir(s):
        rel.t += max(s, 1.0)
        voltas['n'] += 1

    cont = await loop_continuo(
        esc, analisar=analisar, gate=lambda: None,
        aplicar=lambda r: None, parar=lambda: voltas['n'] >= 4,
        agora=rel, dormir=dormir, guard_borda_s=0.0,
        max_rodadas=2)
    # Erro por par e isolado na rodada; loop nao derruba.
    assert cont['rodadas'] == 2 and cont['erros'] >= 1


# ---- perfil instalador + wiring ----

def test_flag_ligada_no_perfil_instalador():
    from scripts.launcher_demo_continuo import _PERFIL_ENV_FIXA
    assert _PERFIL_ENV_FIXA['ODT_ANALISE_CONTINUA'] == '1'


def test_wiring_no_runner_flag_gated():
    fonte = (ROOT / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert "os.environ.get('ODT_ANALISE_CONTINUA') == '1'" in fonte
    assert 'mesclar_staging_na_borda' in fonte
    assert 'analise_continua_stageado' in fonte
    # Sem quorum nao stageia; aplicador vivo fail-closed.
    assert 'analise_continua_sem_quorum' in fonte
    assert 'aplicador_continuo_vivo_nao_ligado' in fonte
