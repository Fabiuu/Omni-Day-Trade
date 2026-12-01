"""Contagem por provedor por ciclo (observabilidade, opt-in)."""
import scripts.aceite_1_live_demo as m


def test_contagem_por_provedor_soma_e_minimo_dos_headers():
    rotas = [
        dict(provider='groq', outcome='ok', status=None,
             ratelimit={'x-ratelimit-remaining-requests': '900',
                        'x-ratelimit-remaining-tokens': '5000'}),
        dict(provider='groq', outcome='erro', status=429,
             ratelimit={'x-ratelimit-remaining-requests': '899',
                        'x-ratelimit-remaining-tokens': '1200'}),
        dict(provider='nvidia', outcome='ok', status=None),
        dict(provider='gemini', outcome='ok', status=None),
        dict(provider='openrouter', outcome='ok', status=None,
             ratelimit={'retry-after': '3'}),
    ]
    r = m.contagem_por_provedor(rotas)
    g = dict(r['groq'])
    g.pop('papeis')
    assert g == dict(chamadas=2, ok=1, n429=1, rem_req_min=899,
                     rem_tok_min=1200)
    assert r['nvidia']['chamadas'] == 1 and r['nvidia']['rem_req_min'] is None
    assert set(r) == {'groq', 'nvidia', 'gemini', 'openrouter'}


def test_contagem_nao_carrega_texto_nem_chave():
    r = m.contagem_por_provedor([dict(provider='groq', outcome='ok',
                                      status=None, agent='favor',
                                      body_redigido='x')])
    assert set(r['groq']) == {'chamadas', 'ok', 'n429', 'rem_req_min',
                              'rem_tok_min', 'papeis'}


def test_chave_do_cycle_log_esta_na_whitelist():
    import pathlib
    src = pathlib.Path(m.__file__).read_text(encoding='utf-8')
    assert "'llm_contagem_provedor'" in src.split('def _anexar_llm_rotas')[0]


def test_tokens_de_entrada_por_papel_real_e_estimado():
    rotas = [
        dict(provider='groq', outcome='ok', agent='favor',
             prompt_tokens=2000, prompt_chars=6000),
        dict(provider='groq', outcome='ok', agent='favor',
             prompt_chars=6400),
        dict(provider='groq', outcome='ok', agent='risk_debate',
             prompt_chars=4000),
        dict(provider='nvidia', outcome='ok', agent='synthesis'),
    ]
    r = m.contagem_por_provedor(rotas)
    f = r['groq']['papeis']['favor']
    # real 2000 e estimado 6400//4=1600: media 1800, max 2000
    assert f == dict(n=2, tok_in_max=2000, n_real=1, n_estimado=1,
                     tok_in_med=1800)
    assert r['groq']['papeis']['risk_debate']['tok_in_med'] == 1000
    assert r['groq']['papeis']['risk_debate']['n_real'] == 0
    assert r['nvidia']['papeis'] == {}
