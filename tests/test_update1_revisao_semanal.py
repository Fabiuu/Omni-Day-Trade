"""Guardas do item 19 rev4 (revisao semanal de domingo)."""
from engine.data.revisao_semanal import revisar

REF = 1_800_000_000  # epoch qualquer


def _op(ts, result='win', symbol='EURUSD', profit=None):
    if profit is None:
        profit = 0.9 if result == 'win' else -1.0
    return {'decided_at': ts, 'result': result, 'symbol': symbol,
            'direction': 'CALL', 'profit': profit, 'conta': 'DEMO'}


def test_semana_sem_dados_marcada():
    r = revisar([], REF)
    assert r['estado'] == 'sem_dados'
    assert r['sugestoes'] == [] and r['acerto'] is None


def test_fora_da_janela_nao_entra():
    ops = [_op(REF - 8 * 86400), _op(REF + 60), _op(REF - 1)]
    r = revisar(ops, REF)
    assert r['ops'] == 1


def test_totais_e_acerto():
    ops = [_op(REF - 100, 'win')] * 6 + [_op(REF - 100, 'loss')] * 4
    r = revisar(ops, REF)
    assert r['liquidadas'] == 10 and r['wins'] == 6
    assert abs(r['acerto'] - 0.6) < 1e-9
    assert r['estado'] == 'ok'


def test_sugestao_aperto_com_30_ops_e_2pp():
    # 30 ops no mesmo par/hora, acerto 0.40; breakeven estimado 0.9/(0.9+1)=~0.474
    ops = [_op(REF - 100 - i, 'win' if i < 12 else 'loss') for i in range(30)]
    r = revisar(ops, REF)
    assert len(r['sugestoes']) == 1
    s = r['sugestoes'][0]
    assert s['tipo'] == 'apertar_par_hora' and s['n'] == 30
    assert 'tighten-only' in s['base']
    assert s['aplicacao'].startswith('manual')


def test_amostra_menor_que_30_nunca_sugere():
    ops = [_op(REF - 100 - i, 'loss') for i in range(29)]
    r = revisar(ops, REF)
    assert r['sugestoes'] == []
    assert r['amostra_insuficiente'][0]['n'] == 29


def test_segmento_bom_nao_sugere():
    ops = [_op(REF - 100 - i, 'win' if i < 25 else 'loss') for i in range(30)]
    r = revisar(ops, REF)
    assert r['sugestoes'] == [] and r['segmentos_fracos'] == []


def test_lixo_nas_ops_ignorado():
    ops = [None, 'x', {}, {'decided_at': 'ontem'},
           {'decided_at': True}, _op(REF - 1)]
    r = revisar(ops, REF)
    assert r['ops'] == 1
    r2 = revisar(None, REF)
    assert r2['estado'] == 'sem_dados'


def test_nunca_sugere_afrouxar():
    tipos = revisar([_op(REF - 1)] * 40, REF)['sugestoes']
    assert all(s['tipo'] == 'apertar_par_hora' for s in tipos)


def test_breakeven_degenerado_vira_none():
    # W+L ~ 0 com residuo de ponto flutuante: breakeven NUNCA inventa numero
    from engine.reporting_desempenho import breakeven
    ops = [_op(REF - i, 'win', profit=0.9) for i in range(3)]
    ops += [_op(REF - 10 - i, 'loss', profit=0.9) for i in range(3)]
    assert breakeven(ops) is None
