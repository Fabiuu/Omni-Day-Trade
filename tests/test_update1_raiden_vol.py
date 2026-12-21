"""update1 (Raiden aprende, decisão registrada + desenho confirmado 13:11):
bloqueio NOVO tighten-only por volatilidade alta - so bloqueia
entrada quando o historico mostra >=30 trades liquidados na faixa de
vol alta (regime 'volatile' ou ATR/close acima do limiar calibrado
    da granularidade, M1 no motor) com taxa abaixo do
breakeven (1/(1+payout)) com margem de 5%. Sem dados NUNCA bloqueia;
soma ao guard (calendario/Tokei), NUNCA libera; ligado por padrao,
sem flag opt-in; motivo visivel no diario (guard_reason).
"""
import time

from engine.agents.forex_role_pipeline import prepare_role_readings
from engine.data.agent_learning import raiden_guard_vol
from engine.storage.forex_agent_settlement_json import (
    save_agent_settlement)
import scripts.aceite_1_live_demo as runner

NOW = int(time.time())


def _rec(cid, result, regime=None, indicators=None, agent='analyst_technical'):
    rec = dict(schema_version=1,
               memory_id='op:%d:%s' % (cid, agent),
               conta='DEMO', operation_id='op:%d' % cid,
               contract_id=cid, cycle_id='frxEURUSD:1700',
               symbol='frxEURUSD', direction='CALL',
               decided_at=NOW - 900, settled_at=NOW, result=result,
               profit=0.94 if result == 'win' else -1.0,
               agent=agent, agent_kind='vote',
               vote={'direction': 'CALL', 'confidence': 0.7,
                     'status': 'available'},
               control=None, provenance='demo_verified',
               code_hash='9' * 40)
    if regime:
        rec['regime'] = regime
    if indicators:
        rec['indicators'] = indicators
    return rec


def _loja(tmp_path, n, wins, regime='volatile'):
    for i in range(n):
        save_agent_settlement(
            tmp_path, _rec(1000 + i, 'win' if i < wins else 'loss',
                           regime=regime))


def test_sem_dados_nunca_bloqueia(tmp_path):
    out = raiden_guard_vol(tmp_path, regime_atual='volatile')
    assert out['block_new_entries'] is False
    assert out['reason_code'] == 'raiden_sem_amostra'


def test_fora_da_faixa_nunca_bloqueia(tmp_path):
    _loja(tmp_path, 40, 0)
    out = raiden_guard_vol(tmp_path, regime_atual='calm')
    assert out['block_new_entries'] is False
    assert out['reason_code'] == 'raiden_fora_da_faixa'


def test_atr_ratio_atual_conta_como_faixa(tmp_path):
    out = raiden_guard_vol(tmp_path, atr_ratio_atual=0.0006)
    assert out['reason_code'] == 'raiden_sem_amostra'
    out2 = raiden_guard_vol(tmp_path, atr_ratio_atual=0.0005)
    assert out2['reason_code'] == 'raiden_fora_da_faixa'


def test_amostra_abaixo_de_30_nunca_bloqueia(tmp_path):
    _loja(tmp_path, 29, 0)
    out = raiden_guard_vol(tmp_path, regime_atual='volatile')
    assert out['block_new_entries'] is False
    assert out['reason_code'] == 'raiden_sem_amostra'
    assert out['amostra'] == 29


def test_30_losses_na_faixa_bloqueia_com_motivo(tmp_path):
    _loja(tmp_path, 30, 0)
    out = raiden_guard_vol(tmp_path, regime_atual='volatile')
    assert out['block_new_entries'] is True
    assert out['reason_code'] == 'raiden_vol_alta'
    assert '30' in out['rationale'] and '0 acertos' in out['rationale']


def test_30_wins_na_faixa_nao_bloqueia(tmp_path):
    _loja(tmp_path, 30, 30)
    out = raiden_guard_vol(tmp_path, regime_atual='volatile')
    assert out['block_new_entries'] is False
    assert out['reason_code'] == 'raiden_taxa_ok'


def test_margem_do_breakeven_respeitada(tmp_path):
    # 17/30 = 56.7% > 54.3% (breakeven 57.1% no piso 1.75 com margem 5%):
    # nao bloqueia
    _loja(tmp_path, 30, 17)
    assert raiden_guard_vol(
        tmp_path, regime_atual='volatile')['block_new_entries'] is False
    # adiciona 30 trades 1W/29L: total 18W/60 = 30% < 54.3%: bloqueia
    for i in range(30):
        save_agent_settlement(
            tmp_path, _rec(2000 + i, 'win' if i < 1 else 'loss',
                           regime='volatile'))
    out = raiden_guard_vol(tmp_path, regime_atual='volatile')
    assert out['amostra'] == 60  # 16+2 wins, 60 ops
    assert out['block_new_entries'] is True


def test_payout_total_195_breakeven_51_3(tmp_path):
    # Trava da convencao TOTAL (decisao registrada): payout_medio e
    # SEMPRE total (stake+lucro). 1.95 => breakeven 1/1.95 ~ 51.3%
    # (margem=0.0 para travar o breakeven puro; o default 0.05 aplica
    # 5% de folga por cima deste valor).
    _loja(tmp_path, 30, 0)
    out = raiden_guard_vol(tmp_path, regime_atual='volatile',
                           payout_medio=1.95, margem=0.0)
    assert abs(out['breakeven_ref'] - 1.0 / 1.95) < 1e-6


def test_payout_taxa_095_e_invalida_cai_no_piso(tmp_path):
    # Taxa (0.95, lucro/stake) NAO e aceita: convencao unica e TOTAL.
    # Entrada <= 1 = invalida => fallback piso forex_min_payout_total
    # (1.75 => breakeven 1/1.75 ~ 57.1%), nunca o breakeven da taxa.
    _loja(tmp_path, 30, 0)
    out = raiden_guard_vol(tmp_path, regime_atual='volatile',
                           payout_medio=0.95, margem=0.0)
    assert abs(out['breakeven_ref'] - 1.0 / 1.75) < 1e-6


def test_trades_fora_da_faixa_nao_contam(tmp_path):
    _loja(tmp_path, 40, 0, regime='calm')
    out = raiden_guard_vol(tmp_path, regime_atual='volatile')
    assert out['reason_code'] == 'raiden_sem_amostra'
    assert out['amostra'] == 0


def test_dedupe_por_operacao(tmp_path):
    save_agent_settlement(tmp_path, _rec(3000, 'loss', regime='volatile'))
    save_agent_settlement(tmp_path, _rec(3000, 'loss', regime='volatile',
                                         agent='favor'))
    out = raiden_guard_vol(tmp_path, regime_atual='volatile')
    assert out['amostra'] == 1


def test_payout_invalido_usa_default(tmp_path):
    _loja(tmp_path, 30, 0)
    out = raiden_guard_vol(tmp_path, regime_atual='volatile',
                           payout_medio=-1)
    assert out['block_new_entries'] is True
    assert out['breakeven_ref'] == raiden_guard_vol(
        tmp_path, regime_atual='volatile')['breakeven_ref']


def _args_limpo(usd):
    from engine.data.ff_calendar import FF_CALENDAR_URL
    now = 1795089600
    event = dict(title='CPI', currency='USD', impact='High',
                 forecast='2', previous='1', sourceURL=FF_CALENDAR_URL,
                 source='forex_factory', epoch=now)
    # consulta FORA da janela do evento = guard limpo
    return dict(enabled=True, events=[event], symbol='frxEURUSD',
                as_of_epoch=now + 1801, broker_market_open=True,
                usd_context=usd, max_age_s=120)


def test_wiring_vol_gate_soma_ao_guard():
    usd = {'available': False, 'label': 'PROXY', 'return': None,
           'as_of_epoch': 1, 'previous_epoch': 0}
    limpo = prepare_role_readings(**_args_limpo(usd))
    assert limpo['block_new_entries'] is False
    bloq = prepare_role_readings(
        **(_args_limpo(usd) | {'vol_gate': {
            'block_new_entries': True, 'reason_code': 'raiden_vol_alta',
            'rationale': 'Raiden: 30 trades na faixa, 40%'}}))
    assert bloq['block_new_entries'] is True
    guard = bloq['readings']['entry_timer']
    assert guard['reason_code'] == 'raiden_vol_alta'
    assert '30 trades' in guard['rationale']


def test_wiring_vol_gate_nunca_libera():
    now = 1795089600
    from engine.data.ff_calendar import FF_CALENDAR_URL
    event = dict(title='CPI', currency='USD', impact='High',
                 forecast='2', previous='1', sourceURL=FF_CALENDAR_URL,
                 source='forex_factory', epoch=now)
    usd = {'available': False, 'label': 'PROXY', 'return': None,
           'as_of_epoch': 1, 'previous_epoch': 0}
    args = dict(enabled=True, events=[event], symbol='frxEURUSD',
                as_of_epoch=now, broker_market_open=True,
                usd_context=usd, max_age_s=120)
    base = prepare_role_readings(**args)
    assert base['block_new_entries'] is True
    motivo_base = base['readings']['entry_timer']['reason_code']
    # vol_gate SEM bloqueio nao libera um guard ja bloqueado
    out = prepare_role_readings(
        **(args | {'vol_gate': {'block_new_entries': False}}))
    assert out['block_new_entries'] is True
    assert out['readings']['entry_timer']['reason_code'] == motivo_base
    # vol_gate com bloqueio NAO sobrepoe o motivo de um guard ja preso
    out2 = prepare_role_readings(
        **(args | {'vol_gate': {'block_new_entries': True,
                                'reason_code': 'raiden_vol_alta'}}))
    assert out2['readings']['entry_timer']['reason_code'] == motivo_base


def test_leitura_do_aceite_ok_e_falha_sem_bloqueio(tmp_path):
    contexts = {'analyst_volatility': {
        'regime': 'volatile', 'close': 1.08,
        'indicators': {'atr_14': 0.005}}}
    out = runner._raiden_vol_gate_leitura(contexts, tmp_path, None)
    assert out['reason_code'] == 'raiden_sem_amostra'
    assert out['block_new_entries'] is False
    # contexto quebrado = None (sem bloqueio, legado)
    assert runner._raiden_vol_gate_leitura(None, tmp_path, None) is not None
    assert runner._raiden_vol_gate_leitura(
        object(), tmp_path, None) is None


def test_linha_tokei_blocked_aceita_guard_reason():
    src = open('scripts/aceite_1_live_demo.py', encoding='utf-8').read()
    assert "'guard_reason'," in src
    assert "reading.get('reason_code') == 'raiden_vol_alta'" in src
    # 2 caminhos da borda + 1 da analise continua fora da borda
    # (frente 2): o mesmo vol_gate barra nos tres.
    assert src.count('vol_gate=_raiden_vol_gate_leitura(') == 3
