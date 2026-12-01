import importlib.util
import pathlib

_p = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / \
    'analise_llm_routes.py'
_s = importlib.util.spec_from_file_location('analise_llm', _p)
m = importlib.util.module_from_spec(_s)
_s.loader.exec_module(m)


def test_resumo_agrupa_ok_429_e_percentis():
    linhas = [
        dict(llm_routes=[
            dict(provider='groq', model='m1', outcome='ok', latency_s=1.0),
            dict(provider='groq', model='m1', outcome='error', status=429,
                 latency_s=0.1)]),
        dict(llm_routes=[
            dict(provider='groq', model='m1', outcome='ok', latency_s=3.0)]),
        dict(x=1)]
    r = m.resumo(linhas)['groq/m1']
    assert r['n'] == 3 and r['ok'] == 2 and r['http_429'] == 1
    assert r['lat_max_s'] == 3.0 and r['lat_p50_s'] == 1.0
