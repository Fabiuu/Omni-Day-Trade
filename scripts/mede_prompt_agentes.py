"""Medicao OFFLINE do prompt por agente de LLM (pacote 5). Nao altera prompt.

Parte FIXA = system do papel (instrucoes, schema, regra anti-vies, e o
playbook M15 quando ODT_PRE_TREINO=1) + o esqueleto do user prompt (rotulos,
com contexto vazio). Parte VARIAVEL = dados do par/noticias: aqui so o TETO
em chars imposto pelo codigo (cortes do builder), nao o tamanho tipico.
Tokens: so por razao chars/token MEDIDA (2,30 a 2,74 na sonda de 1638
chars, 2 modelos, 1 prompt) e rotulados; a dispersao nao e computavel.
Saida: JSON so com numeros.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.agents.knowledge import compose_directional_system  # noqa: E402
from engine.agents.prompts import (  # noqa: E402
    ANTI_BIAS_INSTRUCTION, build_user_prompt)

AGENTES = ('favor', 'contra', 'analyst_news', 'multiround_debate',
           'risk_debate', 'synthesis')
CHARS_POR_TOKEN = (2.30, 2.74)   # MEDIDA (1 prompt de 1638 chars)
# Tetos de chars da parte variavel impostos pelo codigo (prompts.py e base.py):
TETO_VARIAVEL = {
    'bloco_fontes_json': 8000,      # base.py: len(block) > 8000 recusa
    'evidencias': 6 * 1200,         # payload_excerpt por linha, 6 linhas
    'noticias': 5 * (80 + 300 + 200 + 80 + 30),
    'simulation_meta': 500,
}


def _prefixo_comum(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def prefixo_cache():
    """Prefixo candidato a cache de prompt: o system e igual byte a byte
    entre chamadas (sem data, id ou epoch)? E quanto do user e comum entre
    pares diferentes? A ordem das mensagens e system, depois user (llm.py)."""
    import re
    c1 = {'symbol': 'frxAUDCAD', 'direction': 'CALL', 'payout': 0.85,
          'duration_s': 900, 'regime': 'a', 'indicators': {'rsi': 51.2}}
    c2 = {'symbol': 'frxEURUSD', 'direction': 'PUT', 'payout': 0.8,
          'duration_s': 900, 'regime': 'b', 'indicators': {'rsi': 40.1}}
    u1, u2 = build_user_prompt(c1), build_user_prompt(c2)
    out = {'user_prefixo_comum_chars': _prefixo_comum(u1, u2), 'agentes': {}}
    for a in AGENTES:
        s1 = compose_directional_system(a, incluir_pre_treino=True) + \
            ANTI_BIAS_INSTRUCTION
        s2 = compose_directional_system(a, incluir_pre_treino=True) + \
            ANTI_BIAS_INSTRUCTION
        out['agentes'][a] = {
            'system_chars': len(s1), 'system_identico': s1 == s2,
            'system_tem_data_ou_epoch': bool(re.search(
                r'\d{4}-\d{2}-\d{2}|\b1[0-9]{9}\b', s1))}
    return out


def mede():
    esqueleto = len(build_user_prompt({}))
    out = {'user_prompt_esqueleto_chars': esqueleto,
           'teto_variavel_chars': dict(TETO_VARIAVEL),
           'teto_variavel_total_chars': sum(TETO_VARIAVEL.values()),
           'chars_por_token_medida': list(CHARS_POR_TOKEN),
           'prefixo_cache': prefixo_cache(),
           'agentes': {}}
    for a in AGENTES:
        sem = len(compose_directional_system(a)) + len(ANTI_BIAS_INSTRUCTION)
        com = len(compose_directional_system(a, incluir_pre_treino=True)
                  ) + len(ANTI_BIAS_INSTRUCTION)
        fixo = {'sem_pre_treino': sem + esqueleto,
                'com_pre_treino': com + esqueleto}
        out['agentes'][a] = {
            'system_chars': {'sem_pre_treino': sem, 'com_pre_treino': com},
            'fixo_total_chars': fixo,
            'fixo_tokens_aprox': {
                k: [round(v / CHARS_POR_TOKEN[1]),
                    round(v / CHARS_POR_TOKEN[0])] for k, v in fixo.items()},
        }
    return out


def main():
    print(json.dumps(mede(), indent=1, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
