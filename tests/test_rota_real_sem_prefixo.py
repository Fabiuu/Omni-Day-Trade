"""rota_real sem prefixo de provedor repetido (achado do Driver 00:44).
So rotulo de log: o modelo usado na chamada nao muda."""
from scripts import aceite_1_live_demo as m


def _f(modelo):
    f = object.__new__(m._FailoverLlmClient)
    f.route_providers = ['openrouter']
    f.calls_log = [(0, modelo, 1.0, 'ok', None, None)]
    f.calls_meta = [('contra', 10, 0, modelo, 'ok')]
    return f


def test_on_nao_repete_prefixo(monkeypatch):
    monkeypatch.setenv('ODT_VOTOS_LOG_REAL', '1')
    assert _f('openrouter/free').rota_real_por_papel() == {
        'contra': 'openrouter/free'}
    assert _f('meta/llama').rota_real_por_papel() == {
        'contra': 'openrouter/meta/llama'}


def test_off_e_legado(monkeypatch):
    monkeypatch.delenv('ODT_VOTOS_LOG_REAL', raising=False)
    assert _f('openrouter/free').rota_real_por_papel() == {
        'contra': 'openrouter/openrouter/free'}


def test_modelo_da_chamada_nao_e_alterado(monkeypatch):
    monkeypatch.setenv('ODT_VOTOS_LOG_REAL', '1')
    f = _f('openrouter/free')
    f.rota_real_por_papel()
    assert f.calls_log[0][1] == 'openrouter/free'
