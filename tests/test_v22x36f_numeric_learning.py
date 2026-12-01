"""v22x36f etapa 7: aprendizado de parametros do numerico (Kairo).

Cobre: sinais por indicador (formula do _score_side), hit/miss por
feature com dedup por operacao, pesos Beta (neutro/piso/teto),
confidence_ajustada (nunca zera voto, nunca muda direcao) e o wiring
do runner (flag OFF = byte-identico; flag ON so modula confianca).
"""
import os

from engine.data.numeric_learning import (
    FEATURES_TECNICAS, confidence_ajustada, feature_hit_stats,
    pesos_features_tecnicas, technical_feature_signals)
from engine.storage.forex_agent_settlement_json import (
    save_agent_settlement)

HASH = 'b' * 40
IND = {'ema_20': 1.10, 'ema_50': 1.05, 'macd_hist': 0.01,
       'adx_14': 25.0, 'rsi_14': 50.0}


def _rec(cid, direction, result, indicators=IND, agent='analyst_technical',
         settled=1800000100):
    rec = dict(schema_version=1, memory_id='op:%d:%s' % (cid, agent),
               conta='DEMO', operation_id='op:%d' % cid,
               contract_id=cid, cycle_id='ciclo-teste-%d' % cid,
               symbol='frxEURUSD', direction=direction,
               decided_at=settled - 900, settled_at=settled,
               result=result, profit=0.95 if result == 'win' else -1.0,
               agent=agent, agent_kind='vote',
               vote={'direction': direction, 'confidence': 0.8,
                     'rationale': 'x', 'status': 'available',
                     'reason_code': direction.lower()},
               control=None, provenance='demo_verified', code_hash=HASH)
    if indicators is not None:
        rec['indicators'] = indicators
    return rec


def _loja(tmp_path, registros):
    raiz = tmp_path / 'agents-memory'
    for rec in registros:
        save_agent_settlement(raiz, rec)
    return raiz


def test_sinais_formula_score_side():
    # CALL com tendencia de alta: ema/macd a favor, adx forte, rsi neutro
    sig = technical_feature_signals(IND, 'CALL')
    assert sig == {'ema_cross': 1, 'macd_hist': 1, 'adx_trend': 1,
                   'rsi_extreme': 0}
    # PUT com os mesmos indicadores: ema/macd contra
    sig = technical_feature_signals(IND, 'PUT')
    assert sig['ema_cross'] == -1 and sig['macd_hist'] == -1
    # rsi esticado contra o lado
    assert technical_feature_signals(dict(IND, rsi_14=75), 'CALL')[
        'rsi_extreme'] == -1
    assert technical_feature_signals(dict(IND, rsi_14=25), 'PUT')[
        'rsi_extreme'] == -1
    # adx fraco = neutro (nao conta)
    assert technical_feature_signals(dict(IND, adx_14=10), 'CALL')[
        'adx_trend'] == 0
    # invalido = None, nunca quebra
    assert technical_feature_signals(None, 'CALL') is None
    assert technical_feature_signals(IND, 'HOLD') is None
    assert technical_feature_signals(dict(IND, rsi_14='x'), 'CALL') is None


def test_hit_stats_dedup_e_sinal(tmp_path):
    # op 1: CALL win com indicadores a favor -> hits em ema/macd/adx
    # (mesma op gravada por 2 agentes NAO conta dobrado)
    rec1 = _rec(1, 'CALL', 'win')
    rec2 = _rec(1, 'CALL', 'win', agent='favor')
    # op 2: PUT loss com indicadores de alta -> os sinais a favor do
    # PUT (contra os indicadores) erram: ema/macd somam erros
    rec3 = _rec(2, 'PUT', 'loss')
    # op sem indicators e pulada
    rec4 = _rec(3, 'CALL', 'win', indicators=None)
    raiz = _loja(tmp_path, [rec1, rec2, rec3, rec4])
    stats = feature_hit_stats(raiz)
    # hit = o sinal do indicador (a favor/contra a operacao) previu o
    # resultado: op1 CALL win com sinais a favor = hits; op2 PUT loss
    # com indicadores contra o PUT = o contra estava certo = hit
    assert stats['ema_cross'] == (2, 0)
    assert stats['macd_hist'] == (2, 0)
    # adx e forca (sem lado): op1 a favor+win = hit; op2 a favor+loss = miss
    assert stats['adx_trend'] == (1, 1)
    assert stats['rsi_extreme'] == (0, 0)


def test_pesos_neutros_e_limites(tmp_path):
    raiz = _loja(tmp_path, [])
    pesos = pesos_features_tecnicas(raiz)
    # grafico 2/4 (regra aprovada 12:41/13:40): o conjunto de pesos
    # passa a incluir as features do estudo; neutras sem amostra.
    assert set(pesos) == set(FEATURES_TECNICAS) | set(FEATURES_GRAFICO)
    assert all(p['weight'] == 1.0 for p in pesos.values())
    # muitas vitorias de uma feature -> peso sobe ate o teto 2.0
    regs = [_rec(100 + i, 'CALL', 'win',
                 indicators=dict(IND, rsi_14=50.0, adx_14=25.0))
            for i in range(300)]
    pesos = pesos_features_tecnicas(_loja(tmp_path, regs))
    assert 1.8 < pesos['ema_cross']['weight'] <= 2.0
    assert pesos['rsi_extreme']['weight'] == 1.0  # sem sinal = neutro


def test_confidence_ajustada():
    pesos = {f: {'weight': 1.0} for f in FEATURES_TECNICAS}
    sig = {'ema_cross': 1, 'macd_hist': 1, 'adx_trend': 0,
           'rsi_extreme': 0}
    # tudo neutro = base inalterada
    assert confidence_ajustada(0.8, sig, pesos) == 0.8
    # pesos altos sobem ate o teto 0.9; baixos descem ate o piso 0.3
    altos = {f: {'weight': 2.0} for f in FEATURES_TECNICAS}
    assert confidence_ajustada(0.8, sig, altos) == 0.9
    baixos = {f: {'weight': 0.5} for f in FEATURES_TECNICAS}
    assert confidence_ajustada(0.5, sig, baixos) == 0.3
    # sem features ativas / entrada invalida = base (fail-closed)
    assert confidence_ajustada(0.8, None, altos) == 0.8
    assert confidence_ajustada(0.8, {'adx_trend': 0}, altos) == 0.8
    assert confidence_ajustada('x', sig, altos) is None


def test_wiring_runner_flag(tmp_path, monkeypatch):
    from scripts.aceite_1_live_demo import _wrap_numeric_learning
    from engine.agents.base import NumericDirectionalAgent
    from engine.agents.analysts import TechnicalAnalyst, forex_technical_vote

    class _Ctx(dict):
        pass

    candidato = type('C', (), dict(signal=type('S', (), dict(
        symbol='frxEURUSD'))(), duration_s=900))()
    contexto = {'indicators': dict(IND), 'close': 1.10, 'regime': 'trend',
                'symbol': 'frxEURUSD', 'duration_s': 900}

    agent = NumericDirectionalAgent(
        TechnicalAnalyst(), forex_technical_vote,
        source_keys=('indicators', 'close', 'regime'))

    # flag OFF: direction_fn intacta (mesmo objeto)
    monkeypatch.delenv('ODT_APRENDIZADO_NUMERICO', raising=False)
    original = agent.direction_fn
    assert _wrap_numeric_learning([agent], tmp_path)[0].direction_fn is original

    # flag ON com loja vazia: voto identico ao legado
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    _wrap_numeric_learning([agent], tmp_path)
    legado = forex_technical_vote(candidato, contexto)
    novo = agent.direction_fn(candidato, contexto)
    assert novo == legado

    # flag ON com dados ruins da feature -> confianca cai, direcao fica
    regs = [_rec(200 + i, 'PUT', 'win') for i in range(40)]
    _loja(tmp_path / 'w', regs)
    _wrap_numeric_learning([agent], tmp_path / 'w')
    diag = {}
    novo = agent.direction_fn(candidato, contexto, diag=diag)
    assert novo['direction'] == legado['direction']
    assert novo['confidence'] < legado['confidence']
    assert 0.3 <= novo['confidence'] <= 0.9
    assert diag['numeric_learning']['base'] == legado['confidence']


def test_aplica_fator_numerico_runner(tmp_path, monkeypatch):
    from scripts.aceite_1_live_demo import _aplica_fator_numerico
    pw = (('analyst_technical', '1.5'), ('favor', '1'))
    ctx = {'analyst_technical': {
        'indicators': dict(IND), 'close': 1.10, 'regime': 'trend'}}
    # flag OFF: policy identica
    monkeypatch.delenv('ODT_APRENDIZADO_NUMERICO', raising=False)
    assert _aplica_fator_numerico(pw, 'aprendido_v1', tmp_path, ctx) == (
        pw, 'aprendido_v1')
    # flag ON sem dados: fator 1.0 = policy identica
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    assert _aplica_fator_numerico(pw, 'aprendido_v1', tmp_path, ctx) == (
        pw, 'aprendido_v1')
    # flag ON com indicadores errando: peso do Kairo cai, demais intactos
    regs = [_rec(400 + i, 'PUT', 'win') for i in range(300)]
    _loja(tmp_path / 'w2', regs)
    nova, versao = _aplica_fator_numerico(pw, 'aprendido_v1',
                                          tmp_path / 'w2', ctx)
    assert versao == 'aprendido_v1'
    assert float(dict(nova)['analyst_technical']) < 1.5
    assert float(dict(nova)['analyst_technical']) >= 1.5 * 0.5
    assert dict(nova)['favor'] == '1'
    # sem contexto do Kairo: policy identica (fail-closed)
    assert _aplica_fator_numerico(pw, 'aprendido_v1',
                                  tmp_path / 'w2', {}) == (pw, 'aprendido_v1')


def test_azathoth_calibracao_margem(tmp_path, monkeypatch):
    from engine.agents.timemachine import forex_monte_carlo_vote
    from engine.data.agent_learning import agente_fator_redutor
    from scripts.aceite_1_live_demo import _wrap_numeric_learning
    from engine.agents.base import NumericDirectionalAgent
    from engine.agents.timemachine import MonteCarloAgent

    candidato = type('C', (), dict(signal=type('S', (), dict(
        symbol='frxEURUSD'))(), duration_s=900))()
    # returns com leve vies de alta: pwin perto do breakeven
    returns = [0.0004] * 40 + [-0.0003] * 20
    contexto = {'returns': returns, 'duration_s': 900,
                'granularity_s': 60, 'gross_payout': 1.95,
                'symbol': 'frxEURUSD'}
    base = forex_monte_carlo_vote(candidato, contexto)
    legado = forex_monte_carlo_vote(candidato, contexto, margin_extra=0.0)
    assert base == legado  # default = byte-identico
    # margem extra so aperta: nunca cria voto novo
    apertado = forex_monte_carlo_vote(candidato, contexto,
                                      margin_extra=0.05)
    assert apertado is None or apertado['direction'] == base['direction']
    assert apertado is None or \
        apertado['confidence'] <= base['confidence'] + 1e-9
    # invalido = 0.0
    assert forex_monte_carlo_vote(candidato, contexto,
                                  margin_extra='x') == base

    # fator redutor do agente: sem amostra = 1.0; errando = 0.5
    assert agente_fator_redutor(tmp_path / 'v', 'timemachine') == 1.0
    regs = [_rec(500 + i, 'CALL', 'loss', agent='timemachine',
                 settled=1800400000 + i * 900) for i in range(300)]
    raiz = _loja(tmp_path / 'w4', regs)
    assert agente_fator_redutor(raiz, 'timemachine') == 0.5

    # wiring: flag ON com historico ruim envolve o timemachine
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    agent = NumericDirectionalAgent(
        MonteCarloAgent(), forex_monte_carlo_vote,
        source_keys=('returns', 'duration_s', 'granularity_s',
                     'gross_payout'))
    _wrap_numeric_learning([agent], tmp_path / 'w4')
    diag = {}
    out = agent.direction_fn(candidato, contexto, diag=diag)
    if out is None:
        assert diag.get('azathoth_calibracao') == {'margin_extra': 0.025}
    else:
        assert out['direction'] == base['direction']
    # flag OFF: objeto intacto
    monkeypatch.delenv('ODT_APRENDIZADO_NUMERICO', raising=False)
    agent2 = NumericDirectionalAgent(
        MonteCarloAgent(), forex_monte_carlo_vote,
        source_keys=('returns', 'duration_s', 'granularity_s',
                     'gross_payout'))
    assert _wrap_numeric_learning([agent2], tmp_path)[
        0].direction_fn is forex_monte_carlo_vote


# v22x36f grafico 2/4 (decisão registrada, item 8) + 13c.

from engine.data.numeric_learning import (FEATURES_GRAFICO,
                                          chart_feature_signals)

CHART = {'plus_di_cross': 1, 'stoch_extreme': 0, 'bollinger_touch': 0,
         'candle_pattern': 1, 'pivot_sr': 0, 'fibonacci_zone': 0,
         'mtf_trend': 1}
VELA_ALTA = {'open': 1.10, 'high': 1.11, 'low': 1.09, 'close': 1.105}


def test_chart_feature_signals_formula():
    sig = chart_feature_signals(CHART, 'CALL', VELA_ALTA)
    assert sig['plus_di_cross'] == 1 and sig['candle_pattern'] == 1
    assert sig['mtf_trend'] == 1 and sig['stoch_extreme'] == 0
    assert sig['entry_discipline'] == 1
    sig_put = chart_feature_signals(CHART, 'PUT', VELA_ALTA)
    assert sig_put['plus_di_cross'] == -1
    assert sig_put['entry_discipline'] == -1
    # entrada invalida = None
    assert chart_feature_signals(None, 'CALL') is None
    assert chart_feature_signals(CHART, 'LADO') is None
    # sem vela: entry_discipline ausente (nao neutro inventado)
    sig_sem = chart_feature_signals(CHART, 'CALL')
    assert 'entry_discipline' not in sig_sem


def test_stats_com_grafico_na_memoria(tmp_path):
    # operacao ganha em CALL com sinais de grafico a favor
    rec = _rec(1, 'CALL', 'win')
    rec['chart_signals'] = CHART
    rec['chart_last_candle'] = VELA_ALTA
    loja = _loja(tmp_path, [rec])
    stats = feature_hit_stats(loja)
    assert stats['plus_di_cross'] == (1, 0)
    assert stats['entry_discipline'] == (1, 0)
    # neutro nao conta
    assert stats['stoch_extreme'] == (0, 0)
    # memoria sem os campos = so tecnicas (legado)
    stats2 = feature_hit_stats(_loja(tmp_path / 'b', [_rec(2, 'CALL', 'win')]))
    assert stats2['plus_di_cross'] == (0, 0)
    assert set(stats2.keys()) == set(FEATURES_TECNICAS) | set(FEATURES_GRAFICO)


def test_pesos_grafico_neutros_sem_amostra(tmp_path):
    loja = _loja(tmp_path, [])
    pesos = pesos_features_tecnicas(loja)
    assert pesos['plus_di_cross']['weight'] == 1.0
    assert pesos['entry_discipline']['weight'] == 1.0


def test_fator_numerico_com_grafico_no_seletor(tmp_path, monkeypatch):
    # decisão registrada: sinais do grafico entram na MESMA media do
    # fator redutor do Kairo no select (clamp 0.5-1.0, nunca gate).
    from scripts.aceite_1_live_demo import _aplica_fator_numerico
    pw = (('analyst_technical', '1.5'), ('favor', '1'))
    ctx_sem = {'analyst_technical': {
        'indicators': dict(IND), 'close': 1.10, 'regime': 'trend'}}
    ctx_com = {'analyst_technical': {
        'indicators': dict(IND), 'close': 1.10, 'regime': 'trend',
        'chart_signals': dict(CHART),
        'chart_last_candle': dict(VELA_ALTA)}}
    monkeypatch.setenv('ODT_APRENDIZADO_NUMERICO', '1')
    # indicadores tecnicos NEUTROS (sem memoria deles), grafico errando
    regs = []
    for i in range(300):
        r = _rec(500 + i, 'CALL', 'loss')
        r['chart_signals'] = dict(CHART)
        r['chart_last_candle'] = dict(VELA_ALTA)
        regs.append(r)
    _loja(tmp_path / 'w3', regs)
    sem, _ = _aplica_fator_numerico(pw, 'aprendido_v1', tmp_path / 'w3',
                                    ctx_sem)
    com, _ = _aplica_fator_numerico(pw, 'aprendido_v1', tmp_path / 'w3',
                                    ctx_com)
    peso_sem = float(dict(sem)['analyst_technical'])
    peso_com = float(dict(com)['analyst_technical'])
    # com os sinais do grafico errando, o peso cai mais (ou igual);
    # nunca abaixo do clamp 0.5x
    assert peso_com <= peso_sem
    assert peso_com >= 1.5 * 0.5
    assert dict(com)['favor'] == '1'
