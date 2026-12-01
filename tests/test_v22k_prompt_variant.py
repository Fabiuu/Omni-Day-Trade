# v22k (decisão registrada; o dono aprovou): prompt_variant
# 'anti_bias' vira DEFAULT ON em PRODUCAO via flag --prompt-variant do
# runner (default 'anti_bias'; 'atual' = fallback). O default do ENGINE
# segue 'atual' (legado byte-identico): um default ON no engine
# invalidaria a premissa de testes pinados antigos (ex.:
# test_forex_directional_wrapper confere o system_prompt exato sem
# passar prompt_variant). Sem ajuste de sintese; quorum/limiares
# intactos. Testes NOVOS; nenhum antigo alterado.
import pytest

from engine.agents.base import DirectionalAgent
from engine.agents.prompts import ANTI_BIAS_INSTRUCTION
from engine.agents.team import build_team


class _Client:
    async def complete(self, system, user, model):
        return ('{"direction":"CALL","confidence":0.7,'
                '"rationale":"fluxo"}')


class _Inner:
    name = 'favor'

    async def analyze(self, candidate, context):
        return {}


def _agente(**kw):
    return DirectionalAgent(_Inner(), _Client(), 'modelo-a',
                            system_prompt='voce vota em JSON',
                            source_keys=('fechamentos',), **kw)


def test_default_engine_atual_byte_identico():
    a = _agente()
    assert a.system_prompt == 'voce vota em JSON'
    assert 'Regra de evidencia' not in a.system_prompt


def test_anti_bias_explicito_acrescenta_instrucao():
    a = _agente(prompt_variant='anti_bias')
    assert a.system_prompt.startswith('voce vota em JSON')
    assert a.system_prompt.endswith(ANTI_BIAS_INSTRUCTION.strip())
    assert 'SOMENTE' in a.system_prompt
    assert 'snapshot neutro' in a.system_prompt


def test_variant_invalida_falha_fechado():
    with pytest.raises(ValueError):
        _agente(prompt_variant='agressivo')
    with pytest.raises(ValueError):
        _agente(prompt_variant=True)


def test_build_team_default_legado_e_anti_bias_explicito():
    team = build_team(_Client(), 'modelo-a', profile='forex_v1',
                      directional_enabled=True, memory_enabled=False)
    sem_instrucao = [a for a in team
                     if 'Regra de evidencia'
                     in getattr(a, 'system_prompt', '')]
    assert sem_instrucao == []
    team2 = build_team(_Client(), 'modelo-a', profile='forex_v1',
                       directional_enabled=True, memory_enabled=False,
                       prompt_variant='anti_bias')
    com_instrucao = [a for a in team2
                     if 'Regra de evidencia'
                     in getattr(a, 'system_prompt', '')]
    assert com_instrucao, 'anti_bias explicito nao chegou aos agentes'


def test_runner_flag_default_on():
    import scripts.aceite_1_live_demo as runner
    src = open(runner.__file__, encoding='utf-8').read()
    assert "--prompt-variant" in src
    assert "choices=('atual', 'anti_bias')" in src
    # DEFAULT ON de producao (decisão registrada); 'atual' = fallback
    assert "--prompt-variant', default='anti_bias'" in src


def test_runner_real_entrega_anti_bias_aos_agentes():
    # decisão registrada: prova de que o runner REAL passa anti-vies aos
    # agentes por padrao. A flag default e 'anti_bias' (teste acima) e
    # o runner entrega args.prompt_variant ao build_team:
    import scripts.aceite_1_live_demo as runner
    src = open(runner.__file__, encoding='utf-8').read()
    assert 'prompt_variant=args.prompt_variant' in src
    # e com 'anti_bias' o time sai com a instrucao (caminho funcional):
    team = build_team(_Client(), 'modelo-a', profile='forex_v1',
                      directional_enabled=True, memory_enabled=False,
                      prompt_variant='anti_bias')
    assert any('Regra de evidencia' in getattr(a, 'system_prompt', '')
               for a in team)
