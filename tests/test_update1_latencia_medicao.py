"""Guardas do item 13 rev4 (medicao de latencia, fase A)."""
from engine.data.latencia_medicao import etapas, resumo


def test_etapas_completas():
    e = etapas({'signal_epoch': 1000, 'intent_ms': 1002500,
                'fill_epoch': 1003, 'ask_price': 1.0, 'buy_price': 1.05})
    assert e['borda_intencao_s'] == 2.5
    assert e['intencao_preenchimento_s'] == 0.5
    assert abs(e['slippage_preco'] - 0.05) < 1e-9


def test_campo_ausente_vira_none_nunca_inventado():
    e = etapas({'signal_epoch': 1000})
    assert e == {'borda_intencao_s': None, 'intencao_preenchimento_s': None,
                 'slippage_preco': None}


def test_lixo_nos_campos_ignorado():
    e = etapas({'signal_epoch': 'mil', 'intent_ms': None, 'fill_epoch': True,
                'ask_price': float('nan'), 'buy_price': '1.0'})
    assert all(v is None for v in e.values())


def test_registro_nao_dict_nao_quebra():
    for reg in (None, 42, 'x', [1], 1.5):
        assert all(v is None for v in etapas(reg).values())


def test_slippage_so_com_os_dois_precos():
    assert etapas({'ask_price': 1.0})['slippage_preco'] is None
    assert etapas({'buy_price': 1.0})['slippage_preco'] is None


def test_resumo_agrega_e_conta():
    regs = [{'signal_epoch': 100, 'intent_ms': 101000 + i * 1000,
             'fill_epoch': 102 + i, 'ask_price': 1.0, 'buy_price': 1.0}
            for i in range(10)]
    r = resumo(regs)
    assert r['registros'] == 10
    assert r['borda_intencao_s']['n'] == 10
    assert r['borda_intencao_s']['min'] == 1.0
    assert r['borda_intencao_s']['max'] == 10.0
    assert r['slippage_preco']['media'] == 0.0


def test_resumo_vazio_e_lixo():
    assert resumo([])['borda_intencao_s'] is None
    assert resumo(None)['registros'] == 0
    r = resumo([{'signal_epoch': 'x'}, None, {}])
    assert r['registros'] == 3
    assert r['intencao_preenchimento_s'] is None


def test_percentis_sem_amostra_grande():
    r = resumo([{'signal_epoch': 0, 'intent_ms': 1000}])
    assert r['borda_intencao_s']['p50'] == 1.0
    assert r['borda_intencao_s']['p95'] == 1.0
