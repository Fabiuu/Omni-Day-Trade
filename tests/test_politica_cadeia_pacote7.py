"""Pacote 7: politica de cadeia com qwen como 2a rota Groq dos papeis de
saida curta (favor, contra, risk_debate). Arquivo novo, ligado so por
ODT_POLICY_CADEIA=<caminho>; o JSON do pacote 5 segue intacto.

Env necessaria no dry (ver teste): teto de saida abaixo do OTPM do qwen
(1000), senao o cliente Groq (max_tokens 1024) recusa o qwen localmente com
MaxTokensAcimaOtpm.
"""
import json
from pathlib import Path

from engine.agents.llm import OTPM_POR_MODELO, teto_max_tokens
from engine.agents.model_policy import ModelPolicy

DOCS = Path(__file__).resolve().parents[1] / 'docs'
QWEN = 'qwen/qwen3.8-27b'
ENV_TETO = ('favor=768,contra=768,risk_debate=768,synthesis=768,'
            'analyst_news=768')


def _carrega(nome):
    return json.loads((DOCS / nome).read_text(encoding='utf-8'))


def test_politica_valida_e_papeis_iguais():
    novo = _carrega('politica_cadeia_pacote7.json')
    velho = _carrega('politica_cadeia_pacote5.json')
    ModelPolicy.from_dict(novo)
    assert novo['default'] == velho['default']
    assert list(novo['roles']) == list(velho['roles'])


def test_qwen_so_em_papeis_de_saida_curta_e_nunca_no_debate_longo():
    novo = _carrega('politica_cadeia_pacote7.json')
    com_qwen = {r for r, ch in novo['roles'].items()
                if any(x['model'] == QWEN for x in ch)}
    assert com_qwen == {'favor', 'contra', 'risk_debate', 'synthesis',
                        'analyst_news'}
    assert 'multiround_debate' not in com_qwen          # teto 2048


def test_so_adiciona_qwen_e_resto_da_cadeia_igual():
    novo = _carrega('politica_cadeia_pacote7.json')
    velho = _carrega('politica_cadeia_pacote5.json')
    for r, ch in novo['roles'].items():
        sem = [x for x in ch if x['model'] != QWEN]
        sem_v = [x for x in velho['roles'][r] if x['model'] != QWEN]
        assert sem == sem_v, r
        pares = [(x['provider'], x['model']) for x in ch]
        assert len(pares) == len(set(pares)), r
    for r in ('favor', 'contra', 'risk_debate'):
        ch = novo['roles'][r]
        assert ch[1]['model'] == QWEN and ch[0]['model'] != QWEN, r
    # primeira escolha (balde) nao muda: quorum/ordem de voto intactos
    for r in novo['roles']:
        assert novo['roles'][r][0] == velho['roles'][r][0], r


def test_fato_otpm_qwen_exige_teto_de_saida_menor_que_1000():
    assert OTPM_POR_MODELO[QWEN] == 1000
    assert teto_max_tokens('groq', QWEN) == 1000
    from scripts.aceite_1_live_demo import tetos_tokens_por_agente
    tetos = tetos_tokens_por_agente({'ODT_TETO_TOKENS_AGENTE': ENV_TETO})
    for papel in ('favor', 'contra', 'risk_debate', 'synthesis',
                  'analyst_news'):
        assert tetos[papel] < teto_max_tokens('groq', QWEN)
