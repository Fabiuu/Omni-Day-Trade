"""Pacote 5: ModelPolicy com cadeia por papel, ODT_POLICY_CADEIA no runner
(ordem so com a env) e top-N em sombra (marca no log, sem mudar fluxo)."""
import asyncio
import json

import pytest

import scripts.aceite_1_live_demo as runner
from engine.agents.model_policy import (ModelPolicy, ModelPolicyError,
                                        ModelRoute)

R = ModelRoute


def _pol(roles):
    return {'default': {'provider': 'groq', 'model': 'g1'}, 'roles': roles}


def test_policy_cadeia_lista_e_compat_com_rota_unica():
    p = ModelPolicy.from_dict(_pol({
        'favor': [{'provider': 'nvidia', 'model': 'u'},
                  {'provider': 'groq', 'model': 'g2'}],
        'contra': {'provider': 'gemini', 'model': 'x'}}))
    assert p.chain_for('favor') == (R('nvidia', 'u'), R('groq', 'g2'))
    assert p.route_for('favor') == R('nvidia', 'u')
    assert p.chain_for('contra') == (R('gemini', 'x'),)
    assert p.route_for('contra') == R('gemini', 'x')
    assert p.chain_for('risk_debate') == (R('groq', 'g1'),)
    assert p.has_role('favor') and not p.has_role('risk_debate')


def test_policy_cadeia_invalida():
    with pytest.raises(ModelPolicyError):
        ModelPolicy.from_dict(_pol({'favor': []}))
    with pytest.raises(ModelPolicyError):
        ModelPolicy.from_dict(_pol({'favor': [
            {'provider': 'a', 'model': 'b'}, {'provider': 'a', 'model': 'b'}]}))
    with pytest.raises(ModelPolicyError):
        ModelPolicy.from_dict(_pol({'favor': [{'provider': 'a'}]}))
    with pytest.raises(ModelPolicyError):
        ModelPolicy.from_dict(_pol({'favor': [
            {'provider': 'a', 'model': 'b', 'api_key': 'x'}]}))


class _Cli:
    def __init__(self, prov, log, falha=()):
        self.prov, self.log, self.falha = prov, log, set(falha)
        self.last_uso = None

    async def complete(self, system, user, model):
        self.log.append((self.prov, model))
        if model in self.falha:
            raise RuntimeError('x')
        return '{"direction":"CALL"}'


def _fc(log, falha=()):
    cl = [_Cli('groq', log, falha), _Cli('nvidia', log, falha),
          _Cli('gemini', log, falha)]
    mpc = [['g1', 'g2'], ['u'], ['gm']]
    f = runner._FailoverLlmClient(cl, ['g1', 'g2', 'u', 'gm'],
                                  provider='groq+nvidia+gemini',
                                  models_per_client=mpc)
    f.route_providers = ['groq', 'nvidia', 'gemini']
    return f


def _run(f, agent):
    return asyncio.run(f.complete('s', 'u', 'g1', agent=agent))


def test_sem_cadeia_ordem_legada_byte_identica():
    log = []
    f = _fc(log)
    assert f.cadeia_papeis is None
    _run(f, 'favor')
    assert log == [('groq', 'g1')]
    assert f._rotas() == f._rotas('favor') == [(0, 'g1'), (0, 'g2'),
                                               (1, 'u'), (2, 'gm')]


def test_cadeia_do_papel_ordena_provedor_e_modelo_e_reserva_no_fim():
    log = []
    f = _fc(log)
    f.cadeia_papeis = {'favor': [('nvidia', 'u'), ('groq', 'g2')]}
    _run(f, 'favor')
    assert log == [('nvidia', 'u')]
    assert f._ordem_ki('favor') == [1, 0, 2]
    assert f._modelos_do_papel(0, 'favor') == ['g2', 'g1']
    assert f._rotas('favor') == [(1, 'u'), (0, 'g2'), (0, 'g1'), (2, 'gm')]
    # papel fora da cadeia segue legado
    assert f._ordem_ki('contra') == [0, 1, 2]
    assert f._modelos_do_papel(0, 'contra') == ['g1', 'g2']


def test_cadeia_cai_na_reserva_quando_principal_falha():
    log = []
    f = _fc(log, falha={'u'})
    f.cadeia_papeis = {'favor': [('nvidia', 'u'), ('groq', 'g2')]}
    _run(f, 'favor')
    assert log == [('nvidia', 'u'), ('groq', 'g2')]


def test_cadeia_da_env_ausente_vazia_e_filtra_rotas_desconhecidas(tmp_path):
    mpc = [['g1', 'g2'], ['u']]
    prov = ['groq', 'nvidia']
    assert runner._cadeia_papeis_da_env({}, prov, mpc) is None
    assert runner._cadeia_papeis_da_env(
        {'ODT_POLICY_CADEIA': '  '}, prov, mpc) is None
    arq = tmp_path / 'p.json'
    arq.write_text(json.dumps(_pol({
        'favor': [{'provider': 'nvidia', 'model': 'u'},
                  {'provider': 'nada', 'model': 'z'},
                  {'provider': 'groq', 'model': 'g2'}],
        'risk_debate': [{'provider': 'nada', 'model': 'z'}],
        'papel_inexistente': {'provider': 'groq', 'model': 'g1'}})),
        encoding='utf-8')
    out = runner._cadeia_papeis_da_env(
        {'ODT_POLICY_CADEIA': str(arq)}, prov, mpc)
    assert out == {'favor': [('nvidia', 'u'), ('groq', 'g2')]}
    arq.write_text('{ruim', encoding='utf-8')
    with pytest.raises(ModelPolicyError):
        runner._cadeia_papeis_da_env({'ODT_POLICY_CADEIA': str(arq)},
                                     prov, mpc)


def test_top_n_sombra_so_com_env_e_so_marca():
    rank = {'A': 1, 'B': 2, 'C': 3}
    s = {'symbol': 'C', 'approved': True}
    runner.marca_top_n_sombra(s, rank, {})
    assert s == {'symbol': 'C', 'approved': True}
    for ruim in ('', '0', 'x', '-1'):
        t = {'symbol': 'C'}
        runner.marca_top_n_sombra(t, rank, {'ODT_LLM_TOP_N_SOMBRA': ruim})
        assert t == {'symbol': 'C'}
    env = {'ODT_LLM_TOP_N_SOMBRA': '2'}
    s = {'symbol': 'C', 'approved': True}
    runner.marca_top_n_sombra(s, rank, env)
    assert (s['rank_borda'], s['top2_teria_cortado'],
            s['top_n_sombra'], s['approved']) == (3, True, 2, True)
    t = {'symbol': 'B'}
    runner.marca_top_n_sombra(t, rank, env)
    assert t['top2_teria_cortado'] is False
    u = {'symbol': 'Z'}
    runner.marca_top_n_sombra(u, rank, env)
    assert u == {'symbol': 'Z'}
    v = {'direction': 'x'}
    runner.marca_top_n_sombra(v, rank, env)
    assert v == {'direction': 'x'}
