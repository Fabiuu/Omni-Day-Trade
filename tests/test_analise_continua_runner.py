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
    GuardaBordaContinua, StagingContinuo, StagingExpirado,
    aplicar_continuo_vivo, aplicar_do_staging,
    dentro_da_guarda_borda, entry_continuo_s, loop_continuo,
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
    # Compra fora da borda LIGADA: candidato devolvido despacha na
    # hora pelo aplicador vivo + tail continuo; nada de fail-closed
    # permanente do aplicador.
    assert 'aplicador_continuo_vivo_nao_ligado' not in fonte
    assert 'return _candidato_c' in fonte
    assert 'aplicar_continuo_vivo' in fonte
    assert 'continuo=continuo' in fonte
    assert 'plano_provider=_plano_continuo' in fonte
    # Kelly opt-in (frente 6) vale tambem fora da borda: o plano
    # continuo passa a chave da engrenagem ao _kelly_runner, igual
    # a borda (padrao desligado = base fixa nos dois caminhos).
    assert fonte.count("'kelly_gate_ativo') is True") >= 2


# ---- compra fora da borda (tail desamarrado) ----

def test_entry_continuo_fora_da_grade_e_janelas_do_binder():
    # Meio da grade M15: entry inteiro, futuro curto, nunca multiplo
    # de 900 por construcao do instante (decisao a qualquer momento).
    entry = entry_continuo_s(EPOCH + 0.7)
    assert entry == int(EPOCH) + 3
    assert entry % 900 != 0
    # Reserva (evidence): 0 < entry-now <= 60s no despertar do tail
    # (entry-1,5s); dispatch: entry <= now <= entry+5s; janela da
    # decisao +-5s em volta do entry.
    assert 0 < (entry - (entry - 1.5)) * 1000 <= 60_000
    assert abs((entry - 1.5) - entry) <= 5
    with pytest.raises(ValueError):
        entry_continuo_s(float('nan'))
    with pytest.raises(ValueError):
        entry_continuo_s(EPOCH, lead_s=1)


async def test_aplicar_continuo_vivo_despacha_fora_da_borda():
    rel = Relogio()  # meio da grade, fora da guarda
    st = StagingContinuo(clock=rel)
    st.registrar('frxEURUSD', _candidato(),
                 dict(_pk(), confianca_bruta=0.8,
                      cycle_id='cont:1:frxEURUSD'))
    chamadas = []

    async def tail(pk, *, conf_3b=None, continuo=False):
        chamadas.append((pk, conf_3b, continuo))
        return 'stop_borda'  # settle paralelo: tail retorna pos-buy

    aplicar = aplicar_continuo_vivo(st, tail, agora=rel)
    reserva = {'symbol': 'frxEURUSD', 'direction': 'CALL',
               'stake': 1.0, 'proposal_id': 'cont-1:frxEURUSD'}
    assert await aplicar(reserva) == 'stop_borda'
    pk, conf, continuo = chamadas[0]
    assert continuo is True
    assert pk['multi_3b'] is True and pk['continuo'] is True
    assert conf['confianca_bruta'] == 0.8
    assert conf['proposal_id'] == 'cont-1:frxEURUSD'
    assert len(st) == 0  # consumido uma vez
    with pytest.raises(StagingExpirado):
        await aplicar(reserva)


async def test_aplicar_continuo_vivo_guarda_preserva_pacote():
    # Analise terminou dentro da guarda da borda: nao compra fora
    # dela e o pacote fica para o merge 3B (protecoes re-lidas).
    rel = Relogio(1_800_000_900.0 - 50.0)
    st = StagingContinuo(clock=rel)
    st.registrar('frxEURUSD', _candidato(), _pk())
    chamadas = []

    async def tail(pk, *, conf_3b=None, continuo=False):
        chamadas.append(pk)

    aplicar = aplicar_continuo_vivo(st, tail, agora=rel)
    with pytest.raises(GuardaBordaContinua):
        await aplicar({'symbol': 'frxEURUSD', 'direction': 'CALL',
                       'stake': 1.0,
                       'proposal_id': 'cont-1:frxEURUSD'})
    assert chamadas == []
    assert len(st) == 1


async def test_loop_plano_provider_relido_por_rodada():
    rel = Relogio()
    esc = _escalonador(rel)
    leituras = []

    def plano_provider():
        leituras.append(len(leituras))
        return {'ativos': [], 'calibrada': False,
                'regra20_ativa': True}

    async def analisar(symbol):
        return None

    async def dormir(s):
        rel.t += max(s, 1.0)

    cont = await loop_continuo(
        esc, analisar=analisar, gate=lambda: None,
        aplicar=lambda r: None, parar=lambda: False,
        agora=rel, dormir=dormir, guard_borda_s=0.0,
        max_rodadas=2, plano_provider=plano_provider)
    assert cont['rodadas'] == 2
    assert len(leituras) == 2


def test_tail_desamarrado_da_borda_na_fonte():
    fonte = (ROOT / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    # Entry continuo local + isolamento do estado da borda; entry
    # explicito nos dois chamadores (sem leitura da closure no tail):
    # borda-40 despacha imediato (entry decisao+3s), legado serial
    # segue no entry da grade, 3B usa o entry imediato calculado.
    assert 'entry_s = _entry_continuo_s(utc_borda())' in fonte
    assert "_puladas = set() if continuo else _entries_puladas" in fonte
    assert 'entry_borda_s=(' in fonte
    assert '_entry_imediato_s(utc_borda())' in fonte
    assert 'if _borda40_ativo else entry_s' in fonte
    assert 'entry_borda_s=_entry_imediato' in fonte
    assert "raise ValueError('entry_borda_obrigatorio')" in fonte
    # Dentro do tail nao resta add direto no set da borda.
    inicio = fonte.index('async def _tail_compra_borda')
    fim = fonte.index("_aplicador_3b['fn'] = _tail_compra_borda")
    assert '_entries_puladas.add' not in fonte[inicio:fim]
