"""Simulacao de cota: usa o medidor real; soma por modelo; failover; voto
faltando por agente."""
import json

from scripts.simula_cota_dia import (simula, main, linha_cenario,
                                     roda_cenarios)

M1, M2 = 'openai/gpt-oss-20b', 'openai/gpt-oss-120b'


def _cfg(**k):
    og = {'tokens_por_chamada': 'HIPOTESE', 'chamadas_por_candidato': 'MEDIDA'}
    c = {'ciclos_por_dia': 100, 'candidatos_por_ciclo': 1,
         'origem': {'ciclos_por_dia': 'HIPOTESE',
                    'candidatos_por_ciclo': 'HIPOTESE'},
         'agentes': {'a': {'rotas': [M1, M2], 'tokens_por_chamada': 100,
                           'chamadas_por_candidato': 1, 'origem': og}}}
    c.update(k)
    return c


def test_abaixo_do_limite_nada_falta_e_soma_por_modelo():
    r = simula(_cfg())
    assert r['por_modelo'][M1] == {'req': 100, 'tokens': 10000,
                                   'pico_tokens_min': r['por_modelo'][M1][
                                       'pico_tokens_min']}
    assert M2 not in r['por_modelo']
    assert r['votos_faltando_por_agente']['a']['total'] == 0


def test_acima_do_rpd_cai_para_o_vizinho_e_depois_falta():
    # 1000*0.95 = 950 req/dia por modelo: 2000 chamadas, 1900 cabem
    r = simula(_cfg(ciclos_por_dia=2000))
    assert r['por_modelo'][M1]['req'] == 950
    assert r['por_modelo'][M2]['req'] == 950
    f = r['votos_faltando_por_agente']['a']
    assert f['total'] == 100 and f['rpd'] == 100


def test_tpd_por_modelo_nao_da_conta():
    c = _cfg(ciclos_por_dia=1000)
    c['agentes']['a']['tokens_por_chamada'] = 300
    r = simula(c)   # 190000 tokens/dia por modelo
    assert r['por_modelo'][M1]['tokens'] <= 190000
    assert r['por_modelo'][M2]['tokens'] <= 190000


def test_cli_le_json(tmp_path, capsys):
    p = tmp_path / 'c.json'
    p.write_text(json.dumps(_cfg(ciclos_por_dia=10)))
    assert main(['--cfg', str(p)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith('base | pior agente: nenhum')


def test_sem_origem_ou_origem_invalida_e_erro():
    import pytest
    c = _cfg()
    del c['origem']
    with pytest.raises(ValueError):
        simula(c)
    c = _cfg()
    c['agentes']['a']['origem']['tokens_por_chamada'] = 'chute'
    with pytest.raises(ValueError):
        simula(c)
    assert simula(_cfg())['origens']['entrada']['ciclos_por_dia'] == 'HIPOTESE'


def test_linha_por_cenario_pior_agente_e_primeiro_a_estourar():
    c = _cfg(ciclos_por_dia=2000)
    c['agentes']['b'] = {'rotas': [M1], 'tokens_por_chamada': 10,
                         'chamadas_por_candidato': 1,
                         'origem': c['agentes']['a']['origem']}
    c['cenarios'] = [{'nome': 'cheio'}, {'nome': 'leve', 'ciclos_por_dia': 10}]
    res = roda_cenarios(c)
    l1 = linha_cenario(*res[0])
    assert l1.startswith('cheio | pior agente: b') and M1 in l1 \
        and '(rpd)' in l1
    assert linha_cenario(*res[1]) == (
        'leve | pior agente: nenhum (0 votos faltando) | '
        'estoura primeiro: nenhum | sem limite conhecido (lacuna): nenhum')


def _ag(rotas, tok=100, **k):
    og = {'tokens_por_chamada': 'HIPOTESE', 'chamadas_por_candidato': 'HIPOTESE'}
    d = {'rotas': rotas, 'tokens_por_chamada': tok,
         'chamadas_por_candidato': 1, 'origem': og}
    d.update(k)
    return d


def _c2(agentes, **k):
    c = {'ciclos_por_dia': 10, 'candidatos_por_ciclo': 5,
         'origem': {'ciclos_por_dia': 'HIPOTESE',
                    'candidatos_por_ciclo': 'HIPOTESE'}, 'agentes': agentes}
    c.update(k)
    return c


def test_top_n_limita_candidatos_por_ciclo():
    r = simula(_c2({'a': _ag([M1])}, top_n=2))
    assert r['por_modelo'][M1]['req'] == 20


def test_cache_poupa_fracao_das_chamadas():
    r = simula(_c2({'a': _ag([M1])}, cache_fracao_poupada=0.5))
    assert r['por_modelo'][M1]['req'] == 25


def test_noticias_compartilhadas_uma_chamada_por_janela():
    # 10 ciclos espalhados em 86400 s (8640 s entre ciclos); janela 15 min
    r = simula(_c2({'n': _ag([M1], compartilhada_min=15)}))
    assert r['por_modelo'][M1]['req'] == 10


def test_reserva_com_limite_extra_e_modelo_sem_limite_listado():
    ex = {'x/free': {'rpd': 5, 'origem': 'MEDIDA (contador /key)'}}
    c = _c2({'a': _ag(['x/free', 'y/sem-limite'])}, limites_extra=ex)
    r = simula(c)
    assert r['por_modelo']['x/free']['req'] == 4      # 5 * 0.95
    assert r['por_modelo']['y/sem-limite']['req'] == 46
    assert r['modelos_sem_limite_conhecido'] == ['y/sem-limite']
    assert 'lacuna): y/sem-limite' in linha_cenario('c', r)
    import pytest
    ex['x/free']['origem'] = 'chute'
    with pytest.raises(ValueError):
        simula(c)


def test_falha_de_modelo_cai_para_a_reserva():
    c = _c2({'a': _ag(['x/ultra', M1])},
            falha_modelo={'x/ultra': {'cada_n': 5}})
    r = simula(c)
    assert r['por_modelo']['x/ultra']['req'] == 40
    assert r['por_modelo'][M1]['req'] == 10
