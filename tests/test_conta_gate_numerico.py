"""Gate numerico (medicao offline): classes concordam/discordam/abstem."""
import json

from scripts import conta_gate_numerico as g


def _v(a, status='available', conf=0.6):
    return {'status': status, 'action': a, 'confidence': conf,
            'reason_code': 'x'}


def _linha(tec, tm, ts, extra=None):
    votes = {'analyst_technical': tec, 'timemachine': tm}
    votes.update(extra or {})
    return json.dumps({'votes': votes, 'symbol': 'frxAUDCAD',
                       'ts_epoch': ts, 'candle_ancora_utc': 1000})


def test_classe_concordam_discordam_abstem():
    assert g.classe({'analyst_technical': _v('CALL'),
                     'timemachine': _v('CALL')}) == 'concordam'
    assert g.classe({'analyst_technical': _v('CALL'),
                     'timemachine': _v('PUT')}) == 'discordam'
    assert g.classe({'analyst_technical': _v('CALL'),
                     'timemachine': _v(None, 'unavailable')}) == 'algum_abstem'
    assert g.classe({}) == 'algum_abstem'


def test_conta_dedup_e_gate():
    l1 = _linha(_v('CALL'), _v('CALL'), 1)
    l2 = _linha(_v('CALL'), _v('PUT'), 2)
    l3 = _linha(_v('CALL'), _v(None, 'unavailable'), 3)
    r = g.conta([l1, l1, l2, l3, 'nao json'])
    assert r['concordam']['candidatos'] == 1
    assert r['discordam']['candidatos'] == 1
    assert r['algum_abstem']['candidatos'] == 1
    assert r['gate']['candidatos'] == 3
    assert r['gate']['cortados'] == 2
    assert r['gate']['chamadas_llm_poupadas_hipotese'] == 12


def test_entrada_cortada_e_contada_com_seletor_real():
    # 5 votos direcionais CALL + tec CALL, tm PUT: entra em 5 de 8 e o
    # gate (discordam) cortaria essa entrada.
    extra = {a: _v('CALL') for a in ('favor', 'contra', 'analyst_news',
                                     'synthesis', 'multiround_debate')}
    r = g.conta([_linha(_v('CALL'), _v('PUT'), 1, extra)])
    assert r['discordam']['candidatos'] == 1
    assert r['discordam']['entraria_5de8'] == 1
    assert r['gate']['entradas_cortadas_5de8'] == 1


def test_marca_gate_sombra_so_com_env_e_sem_mudar_votos(monkeypatch):
    import re
    src = open('scripts/aceite_1_live_demo.py', encoding='utf-8').read()
    m = re.search(r"    def _marca_gate_sombra\(safe\):.*?\n(?=    def )", src, re.S)
    assert m
    ns = {'os': __import__('os')}
    exec(m.group(0).replace('    def', 'def', 1).replace('\n    ', '\n'), ns)
    f = ns['_marca_gate_sombra']
    votes = {'analyst_technical': {'status': 'available', 'action': 'CALL'},
             'timemachine': {'status': 'available', 'action': 'PUT'}}
    s1 = {'votes': votes}
    monkeypatch.delenv('ODT_GATE_SOMBRA', raising=False)
    f(s1)
    assert 'gate_teria_cortado' not in s1
    monkeypatch.setenv('ODT_GATE_SOMBRA', '1')
    f(s1)
    assert s1['gate_teria_cortado'] is True and s1['votes'] is votes
    f(s2 := {'direction': 'x'})
    assert 'gate_teria_cortado' not in s2


def test_diagnostico_so_contagens_e_valores_limitados():
    import json as _j
    from scripts.conta_gate_numerico import diagnostico
    lin = [_j.dumps({'votes': {
        'analyst_technical': {'status': 'available', 'action': 'CALL'},
        'timemachine': {'status': 'unavailable', 'action': None,
                        'reason_code': 'abstain'}}}),
           _j.dumps({'votes': {'timemachine': {'status': 'zzz-livre'}}}),
           'lixo']
    h = diagnostico(lin)
    assert h['analyst_technical|available|CALL|None'] == 1
    assert h['timemachine|unavailable|None|abstain'] == 1
    assert h['timemachine|outro|None|None'] == 1
    assert h['chave_ausente_no_votes'] == 1
    assert all(type(v) is int for v in h.values())


def test_matriz_2x2_e_gate_alternativo():
    import json as _j
    from scripts.conta_gate_numerico import matriz

    def L(i, t, x):
        def v(a):
            return ({'status': 'available', 'action': a, 'confidence': 0.2}
                    if a else {'status': 'unavailable', 'action': None,
                               'reason_code': 'abstain'})
        return _j.dumps({'symbol': 'S', 'ts_epoch': i,
                         'candle_ancora_utc': 'a', 'votes': {
                             'analyst_technical': v(t), 'timemachine': v(x)}})
    r = matriz([L(1, 'CALL', 'CALL'), L(2, 'CALL', 'PUT'), L(3, 'CALL', None),
                L(4, None, None), L(5, None, 'PUT'), L(4, None, None)])
    assert r['candidatos'] == 5
    assert r['matriz_2x2'] == dict(
        tec_disp_tm_disp=2, tec_disp_tm_abstem=1,
        tec_abstem_tm_disp=1, tec_abstem_tm_abstem=1)
    assert r['quando_os_dois_disponiveis'] == dict(concordam=1, discordam=1)
    g = r['gate_alternativo']
    assert (g['cortados'], g['passam_ao_llm']) == (1, 4)
    assert g['chamadas_llm_poupadas_hipotese'] == 6
