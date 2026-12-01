"""Cenario F da simulacao de cota: pacer pelo medidor e custo de tempo."""
import json
from pathlib import Path

from scripts import simula_cota_dia as sim

ROOT = Path(__file__).resolve().parents[1]
M = 'openai/gpt-oss-120b'
LIM = {M: {'rpd': 1000, 'tpd': 200000, 'tpm': 1000}}


def _cfg(**extra):
    c = {'ciclos_por_dia': 1, 'candidatos_por_ciclo': 3,
         'origem': {'ciclos_por_dia': 'HIPOTESE',
                    'candidatos_por_ciclo': 'HIPOTESE'},
         'agentes': {'a': {'rotas': [M], 'tokens_por_chamada': 400,
                           'chamadas_por_candidato': 1,
                           'origem': {'tokens_por_chamada': 'HIPOTESE',
                                      'chamadas_por_candidato': 'HIPOTESE'}}}}
    c.update(extra)
    return c


def test_sem_pacer_rajada_estoura_tpm():
    r = sim.simula(_cfg(), LIM)
    assert r['votos_faltando_por_agente']['a'] == {
        'total': 1, 'rpd': 0, 'tpd': 0, 'tpm': 1}


def test_pacer_espera_janela_e_nao_perde_voto():
    pc = {'prazo_s': 70, 'origem': 'HIPOTESE'}
    r = sim.simula(_cfg(pacer=pc), LIM)
    assert r['votos_faltando_por_agente']['a']['total'] == 0


def test_pacer_com_prazo_curto_perde_por_tpm():
    pc = {'prazo_s': 5, 'origem': 'HIPOTESE'}
    r = sim.simula(_cfg(pacer=pc), LIM)
    assert r['votos_faltando_por_agente']['a']['total'] == 1


def test_resposta_depois_do_prazo_conta_cota_mas_voto_falta():
    pc = {'prazo_s': 10, 'origem': 'HIPOTESE'}
    tm = {M: {'ok_s': 30, 'timeout_s': 0, 'origem': 'HIPOTESE'}}
    r = sim.simula(_cfg(pacer=pc, tempo_modelo=tm), LIM)
    assert r['por_modelo'][M]['req'] == 2
    assert r['votos_faltando_por_agente']['a']['prazo'] == 2


def test_pacer_e_tempo_exigem_origem():
    import pytest
    with pytest.raises(ValueError):
        sim.simula(_cfg(pacer={'prazo_s': 70}), LIM)
    with pytest.raises(ValueError):
        sim.simula(_cfg(tempo_modelo={M: {'ok_s': 1}}), LIM)


def test_arquivo_cenario_f_roda_com_origem_em_toda_entrada():
    cfg = json.loads((ROOT / 'docs' / 'simula_cota_dia_cenarioF.json')
                     .read_text(encoding='utf-8'))
    res = sim.roda_cenarios(cfg)
    nomes = [n for n, _ in res]
    assert nomes[0].startswith('C ') and any(n.startswith('F ') for n in nomes)
    for _, r in res:
        assert sim.linha_cenario('x', r).startswith('x | pior agente')


def test_arquivo_sensibilidade_roda_e_rotula_ciclos_como_hipotese():
    cfg = json.loads((ROOT / 'docs' / 'simula_cota_dia_sensibilidade.json')
                     .read_text(encoding='utf-8'))
    cfg['cenarios'] = [c for c in cfg['cenarios'] if c['ciclos_por_dia'] == 96][:2]
    res = sim.roda_cenarios(cfg)
    assert {r['ciclos'] for _, r in res} == {96}
    for _, r in res:
        assert r['origens']['entrada']['ciclos_por_dia'].startswith(
            'HIPOTESE')


def test_arquivo_tokens_reais_roda_e_rotula_tokens_como_hipotese():
    cfg = json.loads((ROOT / 'docs' / 'simula_cota_dia_tokens_reais.json')
                     .read_text(encoding='utf-8'))
    cfg['cenarios'] = cfg['cenarios'][:2]
    res = sim.roda_cenarios(cfg)
    assert len(res) == 2
    for _, r in res:
        for o in r['origens']['agentes'].values():
            assert o['tokens_por_chamada'].startswith('HIPOTESE')


def test_cache_de_prompt_desconta_so_modelos_listados_e_exige_origem():
    import pytest
    c = _cfg(cache_hit=0.5, cache_modelos=[M],
             cache_origem='HIPOTESE')
    c['agentes']['a']['cache_fixo_tokens'] = 200
    r = sim.simula(c, {M: {'rpd': 1000, 'tpd': 200000, 'tpm': 8000}})
    assert r['por_modelo'][M]['tokens'] == 3 * (400 - 100)
    c2 = _cfg(cache_hit=0.5, cache_modelos=['outro'], cache_origem='HIPOTESE')
    c2['agentes']['a']['cache_fixo_tokens'] = 200
    r2 = sim.simula(c2, {M: {'rpd': 1000, 'tpd': 200000, 'tpm': 8000}})
    assert r2['por_modelo'][M]['tokens'] == 3 * 400
    with pytest.raises(ValueError):
        sim.simula(_cfg(cache_hit=0.5), LIM)


def test_cache_confere_limite_com_tokens_cheios_e_registra_o_desconto():
    # tpm 1100 (margem do medidor): com tokens cheios (800) so cabe 1;
    # o desconto vale so depois (deducao apos o processamento).
    lim = {M: {'rpd': 1000, 'tpd': 200000, 'tpm': 1100}}
    c = _cfg(cache_hit=0.9, cache_modelos=[M], cache_origem='HIPOTESE')
    c['agentes']['a']['tokens_por_chamada'] = 800
    c['agentes']['a']['cache_fixo_tokens'] = 700
    r = sim.simula(c, lim)
    assert r['por_modelo'][M]['req'] == 2   # 170 registrado, 2a cabe


def test_arquivo_cache_roda_com_origem_de_cache():
    cfg = json.loads((ROOT / 'docs' / 'simula_cota_dia_cache.json')
                     .read_text(encoding='utf-8'))
    cfg['cenarios'] = cfg['cenarios'][:3]
    res = sim.roda_cenarios(cfg)
    assert len(res) == 3


def test_teto_de_rpm_bloqueia_e_pacer_espera_o_minuto():
    X = 'nvidia/ultra-x'
    c = _cfg(limites_extra={X: {'rpm': 2, 'origem': 'HIPOTESE'}})
    c['agentes']['a']['rotas'] = [X]
    c['candidatos_por_ciclo'] = 4
    r = sim.simula(c, {})
    assert r['por_modelo'][X]['req'] == 2
    assert r['votos_faltando_por_agente']['a']['rpm'] == 2
    assert r['modelos_so_com_rpm'] == [X]
    assert r['pico_rpm_por_modelo'][X] == 2
    c['pacer'] = {'prazo_s': 130, 'origem': 'HIPOTESE'}
    r2 = sim.simula(c, {})
    assert r2['por_modelo'][X]['req'] == 4
    assert 'so com teto de rpm' in sim.linha_cenario('x', r)


def test_arquivo_ultra40_roda_e_pico_de_rpm_aparece():
    cfg = json.loads((ROOT / 'docs' / 'simula_cota_dia_ultra40.json')
                     .read_text(encoding='utf-8'))
    cfg['cenarios'] = cfg['cenarios'][:2]
    res = sim.roda_cenarios(cfg)
    assert len(res) == 2
    for _, r in res:
        assert r['modelos_so_com_rpm']
        assert 0 < max(r['pico_rpm_por_modelo'].values()) <= 40
