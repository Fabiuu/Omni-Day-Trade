"""Medicao offline do prompt por agente: so numeros, sem alterar prompts."""
import json

from scripts import mede_prompt_agentes as m


def test_mede_seis_agentes_so_numeros():
    r = m.mede()
    assert sorted(r['agentes']) == sorted(m.AGENTES)
    assert len(r['agentes']) == 6
    for a in r['agentes'].values():
        f = a['fixo_total_chars']
        assert f['com_pre_treino'] > f['sem_pre_treino'] > 0
        lo, hi = a['fixo_tokens_aprox']['sem_pre_treino']
        assert 0 < lo < hi
    json.dumps(r)  # serializavel, sem texto de prompt


def test_saida_nao_contem_texto_de_prompt():
    s = json.dumps(m.mede())
    assert 'Papel:' not in s and 'DEMO' not in s


def test_prefixo_cache_system_estavel_e_user_comeca_variavel():
    p = m.prefixo_cache()
    for a in p['agentes'].values():
        assert a['system_identico'] is True
        assert a['system_tem_data_ou_epoch'] is False
    assert p['user_prefixo_comum_chars'] < 20
