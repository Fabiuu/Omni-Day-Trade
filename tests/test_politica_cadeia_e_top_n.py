"""JSON de politica de cadeias do Pacote 5 carrega, e conta_top_n."""
import json
from pathlib import Path

from engine.agents.model_policy import ModelPolicy
from scripts import conta_top_n as ct

_ROOT = Path(__file__).resolve().parents[1]


def test_json_de_cadeias_carrega_com_a_ordem_pedida():
    p = ModelPolicy.from_json_file(
        str(_ROOT / 'docs' / 'politica_cadeia_pacote5.json'))
    prim = {r: [(x.provider, x.model) for x in p.chain_for(r)]
            for r in ('favor', 'risk_debate', 'multiround_debate', 'contra',
                      'synthesis', 'analyst_news')}
    for r, ch in prim.items():
        assert [c[0] for c in ch] == ['groq', 'groq', 'nvidia', 'gemini',
                                      'openrouter']
    assert prim['favor'][0][1].endswith('120b') and prim['favor'][1][1].endswith('20b')
    assert prim['contra'][0][1].endswith('20b') and prim['contra'][1][1].endswith('120b')
    assert prim['multiround_debate'][0][1].endswith('20b')
    assert 'qwen' in prim['synthesis'][0][1] and 'qwen' in prim['analyst_news'][0][1]
    assert all(c[2][0] == 'nvidia' for c in prim.values())


def _l(**k):
    return json.dumps(k)


def test_conta_top_n_por_rank_e_aprovadas_cortadas():
    lin = [
        _l(symbol='A', rank_borda=1, top_n_sombra=2, top2_teria_cortado=False,
           votes={}, approved=False),
        _l(symbol='A', rank_borda=1, top_n_sombra=2, top2_teria_cortado=False,
           approved=True, ts_epoch=1),
        _l(symbol='C', rank_borda=3, top_n_sombra=2, top2_teria_cortado=True,
           votes={}, approved=False),
        _l(symbol='C', rank_borda=3, top_n_sombra=2, top2_teria_cortado=True,
           approved=True, ts_epoch=2),
        _l(symbol='C', rank_borda=3, top_n_sombra=2, top2_teria_cortado=True,
           approved=True, ts_epoch=2),
        _l(symbol='X', approved=True),
        'lixo']
    r = ct.conta(lin)
    assert r['top_n_sombra'] == 2
    assert r['por_rank']['1'] == dict(linhas=2, com_votos=1, aprovadas=1)
    assert r['por_rank']['3'] == dict(linhas=3, com_votos=1, aprovadas=1)
    assert r['aprovadas_total'] == 2
    assert r['aprovadas_que_o_top_n_teria_cortado'] == 1
    assert 'X' not in json.dumps(r) and 'symbol' not in json.dumps(r)


def test_conta_top_n_vazio_sem_marca():
    r = ct.conta([_l(symbol='A', approved=True)])
    assert r == dict(top_n_sombra=None, por_rank={}, aprovadas_total=0,
                     aprovadas_que_o_top_n_teria_cortado=0)


def test_launcher_qwen_so_com_odt_policy_cadeia(tmp_path):
    from scripts import launcher_demo_continuo as L
    pol = tmp_path / 'pol.json'
    pol.write_text(json.dumps({'default': {}, 'roles': {}}), encoding='utf-8')
    base = {'AI_MODELS_GROQ': 'openai/gpt-oss-120b,openai/gpt-oss-20b'}
    sem = dict(base)
    L._qwen_no_groq_se_cadeia(sem)
    assert sem == base
    vazio = dict(base, ODT_POLICY_CADEIA='  ')
    L._qwen_no_groq_se_cadeia(vazio)
    assert vazio['AI_MODELS_GROQ'] == base['AI_MODELS_GROQ']
    com = dict(base, ODT_POLICY_CADEIA=str(pol))
    L._qwen_no_groq_se_cadeia(com)
    assert com['AI_MODELS_GROQ'] == base['AI_MODELS_GROQ'] + ',qwen/qwen3.8-27b'
    L._qwen_no_groq_se_cadeia(com)
    assert com['AI_MODELS_GROQ'].count('qwen/qwen3.8-27b') == 1
    assert com['AI_MODELS_GROQ'].split(',')[-1] == L._QWEN_GROQ
    ausente = {'ODT_POLICY_CADEIA': str(pol)}
    L._qwen_no_groq_se_cadeia(ausente)
    assert ausente['AI_MODELS_GROQ'] == 'qwen/qwen3.8-27b'


def test_launcher_desligado_com_0_false_vazio_e_runner_igual():
    from scripts import launcher_demo_continuo as L
    import scripts.aceite_1_live_demo as R
    for v in ('0', 'false', 'FALSE', 'off', 'no', ''):
        e = {'AI_MODELS_GROQ': 'a,b', 'ODT_POLICY_CADEIA': v}
        L._qwen_no_groq_se_cadeia(e)
        assert e['AI_MODELS_GROQ'] == 'a,b'
        assert R._cadeia_papeis_da_env(
            {'ODT_POLICY_CADEIA': v}, ['groq'], [['a']]) is None


def test_json_e_launcher_usam_o_mesmo_id_do_qwen():
    from scripts import launcher_demo_continuo as L
    p = ModelPolicy.from_json_file(
        str(_ROOT / 'docs' / 'politica_cadeia_pacote5.json'))
    for r in ('synthesis', 'analyst_news'):
        assert p.chain_for(r)[0].model == L._QWEN_GROQ


def test_toda_rota_do_json_existe_no_pool_do_launcher_ou_no_default_nvidia():
    from scripts import launcher_demo_continuo as L
    pool = L._PERFIL_ENV_POOL_LLM
    por_prov = {
        'gemini': set(pool['AI_MODELS_GEMINI'].split(',')),
        'openrouter': set(pool['AI_MODELS_OPENROUTER'].split(',')),
        # nvidia: default de --llm-model do runner (sem AI_MODELS_NVIDIA)
        'nvidia': {'nvidia/nemotron-3-ultra-550b-a55b'}}
    p = ModelPolicy.from_json_file(
        str(_ROOT / 'docs' / 'politica_cadeia_pacote5.json'))
    groq_mortos = set()
    for papel in p.roles:
        for r in p.chain_for(papel):
            if r.provider == 'groq':
                # groq morto para inferencia e removido (ordem expressa
                # do dono): a rota opt-in fica dormente e falha fechada
                groq_mortos.add(r.model)
                continue
            assert r.model in por_prov[r.provider], (papel, r.provider)
    # o conjunto dormente e EXATAMENTE o trilho groq do pacote 5
    assert groq_mortos == {'openai/gpt-oss-120b', 'openai/gpt-oss-20b',
                           'qwen/qwen3.8-27b'}


def test_env_1_true_yes_on_usam_json_padrao_e_caminho_explicito_vale(tmp_path):
    import scripts.aceite_1_live_demo as R
    prov = ['groq', 'nvidia', 'gemini', 'openrouter']
    mpc = [['openai/gpt-oss-120b', 'openai/gpt-oss-20b', 'qwen/qwen3.8-27b'],
           ['nvidia/nemotron-3-ultra-550b-a55b'],
           ['gemini-3.1-flash-lite'],
           ['nvidia/nemotron-3.5-lightning:free']]
    for v in ('1', 'true', 'YES', 'on'):
        out = R._cadeia_papeis_da_env({'ODT_POLICY_CADEIA': v}, prov, mpc)
        assert set(out) == {'favor', 'risk_debate', 'multiround_debate',
                            'contra', 'synthesis', 'analyst_news'}
        assert len(out['favor']) == 5
        assert out['synthesis'][0] == ('groq', 'qwen/qwen3.8-27b')
    arq = tmp_path / 'p.json'
    arq.write_text(json.dumps(_pol_min()), encoding='utf-8')
    out = R._cadeia_papeis_da_env({'ODT_POLICY_CADEIA': str(arq)}, prov, mpc)
    assert out == {'favor': [('groq', 'openai/gpt-oss-20b')]}


def _pol_min():
    return {'default': {'provider': 'groq', 'model': 'openai/gpt-oss-120b'},
            'roles': {'favor': [{'provider': 'groq',
                                 'model': 'openai/gpt-oss-20b'}]}}


def test_rota_ignorada_loga_warning_uma_vez_com_llm_model_real(caplog):
    import logging
    import scripts.aceite_1_live_demo as R
    R._CADEIA_AVISADA.clear()
    prov = ['groq']
    mpc = [['openai/gpt-oss-120b', 'openai/gpt-oss-20b', 'qwen/qwen3.8-27b']]
    with caplog.at_level(logging.WARNING, logger='odt.cadeia'):
        R._cadeia_papeis_da_env({'ODT_POLICY_CADEIA': '1'}, prov, mpc,
                                llm_model='modelo-x')
        n1 = len(caplog.records)
        R._cadeia_papeis_da_env({'ODT_POLICY_CADEIA': '1'}, prov, mpc,
                                llm_model='modelo-x')
    assert n1 >= 1 and len(caplog.records) == n1
    txt = ' '.join(r.getMessage() for r in caplog.records)
    assert 'modelo-x' in txt and 'nvidia/nemotron-3-ultra-550b-a55b' in txt
    assert 'key' not in txt.lower()
    R._CADEIA_AVISADA.clear()


def test_caminho_inexistente_ou_json_invalido_falha_alto_runner_e_launcher(
        tmp_path):
    import pytest as _pt
    import scripts.aceite_1_live_demo as R
    from scripts import launcher_demo_continuo as L
    from engine.agents.model_policy import ModelPolicyError
    prov, mpc = ['groq'], [['openai/gpt-oss-120b']]
    ausente = str(tmp_path / 'nao_existe.json')
    ruim = tmp_path / 'ruim.json'
    ruim.write_text('{ruim', encoding='utf-8')
    sem_roles = tmp_path / 'sem.json'
    sem_roles.write_text('{"default": {}}', encoding='utf-8')
    with _pt.raises(ModelPolicyError, match='nao encontrado'):
        R._cadeia_papeis_da_env({'ODT_POLICY_CADEIA': ausente}, prov, mpc)
    with _pt.raises(ModelPolicyError):
        R._cadeia_papeis_da_env({'ODT_POLICY_CADEIA': str(ruim)}, prov, mpc)
    base = {'AI_MODELS_GROQ': 'a'}
    for caminho, msg in ((ausente, 'nao encontrado'), (str(ruim), 'JSON'),
                         (str(sem_roles), 'default/roles')):
        e = dict(base, ODT_POLICY_CADEIA=caminho)
        with _pt.raises(ValueError, match=msg):
            L._qwen_no_groq_se_cadeia(e)
        assert e['AI_MODELS_GROQ'] == 'a'
    ok = dict(base, ODT_POLICY_CADEIA='1')
    L._qwen_no_groq_se_cadeia(ok)
    assert ok['AI_MODELS_GROQ'].endswith('qwen/qwen3.8-27b')


def test_loga_llm_model_arg_sem_segredo(capsys):
    import scripts.aceite_1_live_demo as R
    R._loga_llm_model_arg('nvidia/nemotron-3-ultra-550b-a55b',
                          ['groq', 'nvidia'])
    err = capsys.readouterr().err
    assert err == ('ODT_LLM_MODEL_ARG llm_model=nvidia/nemotron-3-ultra-'
                   '550b-a55b provedores=groq,nvidia\n')
    R._loga_llm_model_arg(None, None)
    assert 'llm_model=None' in capsys.readouterr().err
