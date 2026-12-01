"""v22x37zq (item 2, o dono 25/11): memoria cross-currency (incluir_moeda)
e so CONTEXTO de prompt: nunca escreve, nunca muda peso nem estatistica."""
import os

from engine.data.agent_learning import (
    agent_hit_stats, agent_hit_stats_par, learned_weights,
    pesos_agente_par, prompt_memoria_texto, similar_ops)
from test_v22x36f_learning import _loja, _rec

AG = ['favor']


def _registros():
    return [_rec(1, 'favor', 'CALL', 'CALL', 'win', settled=1800000100),
            _rec(2, 'favor', 'CALL', 'CALL', 'loss', settled=1800001100),
            _rec(3, 'favor', 'CALL', 'CALL', 'win', settled=1800002100,
                 symbol='frxGBPUSD'),
            _rec(4, 'favor', 'CALL', 'CALL', 'loss', settled=1800003100,
                 symbol='frxUSDJPY')]


def _snapshot(raiz):
    out = {}
    for d, _, fs in os.walk(raiz):
        for f in fs:
            p = os.path.join(d, f)
            out[p] = (os.path.getsize(p), os.path.getmtime_ns(p)
                      if hasattr(os.path, 'getmtime_ns') else os.stat(p).st_mtime_ns)
    return out


def test_incluir_moeda_nao_escreve_nem_muda_pesos(tmp_path):
    raiz = _loja(tmp_path, _registros())
    antes = _snapshot(raiz)
    w0 = learned_weights(raiz, AG)
    st0 = agent_hit_stats(raiz, AG)
    par0 = pesos_agente_par(raiz, AG, 'frxEURUSD')
    parstats0 = agent_hit_stats_par(raiz, AG, 'frxEURUSD')
    sim_sem = similar_ops(raiz, symbol='frxEURUSD', direction='CALL', limit=5)
    sim_com = similar_ops(raiz, symbol='frxEURUSD', direction='CALL',
                          limit=5, incluir_moeda=True)
    txt = prompt_memoria_texto(raiz, 'favor', symbol='frxEURUSD',
                               direction='CALL', incluir_moeda=True)
    assert isinstance(txt, str)
    assert len(sim_com) > len(sim_sem)  # a cruzada entra so no contexto
    assert learned_weights(raiz, AG) == w0
    assert agent_hit_stats(raiz, AG) == st0
    assert pesos_agente_par(raiz, AG, 'frxEURUSD') == par0
    assert agent_hit_stats_par(raiz, AG, 'frxEURUSD') == parstats0
    assert _snapshot(raiz) == antes  # leitura pura


def test_peso_do_par_so_conta_o_proprio_par(tmp_path):
    raiz = _loja(tmp_path, _registros())
    # EURUSD tem 1 acerto e 1 erro; GBPUSD/USDJPY (moeda USD em comum) nao entram
    assert agent_hit_stats_par(raiz, AG, 'frxEURUSD') == {'favor': (1, 1)}


def test_licao_eurusd_aparece_no_prompt_do_eurgbp_marcada_com_origem(tmp_path):
    from engine.data.agent_learning import append_lesson
    raiz = _loja(tmp_path, _registros())

    def lic(op, symbol, settled):
        return dict(operation_id='op:%d' % op, symbol=symbol,
                    direction='CALL', result='loss', profit=-1.0,
                    settled_at=settled, regime=None, votes_call=3,
                    votes_put=1, indicators={},
                    lesson='%s CALL errou -1.00; regime sem-regime' % symbol)
    append_lesson(raiz, lic(10, 'frxEURUSD', 1800005000))
    append_lesson(raiz, lic(11, 'frxAUDJPY', 1800006000))  # sem moeda comum
    antes = _snapshot(raiz)
    w0 = learned_weights(raiz, AG)
    com = prompt_memoria_texto(raiz, 'favor', symbol='frxEURGBP',
                               direction='CALL', incluir_moeda=True)
    assert ('licao cruzada (origem frxEURUSD, moeda EUR): '
            'frxEURUSD CALL errou') in com, com
    assert 'frxAUDJPY' not in com  # nenhuma moeda em comum com EURGBP
    sem = prompt_memoria_texto(raiz, 'favor', symbol='frxEURGBP',
                               direction='CALL')
    assert 'cruzada' not in sem and 'frxEURUSD' not in sem  # opt-in
    assert learned_weights(raiz, AG) == w0
    assert _snapshot(raiz) == antes
