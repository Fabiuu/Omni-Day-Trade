import json

from engine.application.forex_demo_relay import drenar_erros
from engine.ops import erros_log as el


def _env(on=True):
    return {'ODT_ERROS_LOG': '1'} if on else {}


def test_off_nao_grava_nada(tmp_path):
    assert el.registra_erro(tmp_path, 'm', 'FEED_403', env=_env(False)) is None
    assert not (tmp_path / 'errors.jsonl').exists()
    assert not (tmp_path / 'invalid-responses.jsonl').exists()


def test_erro_forcado_chega_no_local_e_no_canal_do_relay(tmp_path):
    seg = 'gsk_' + 'a' * 40
    reg = el.registra_erro(tmp_path, 'news_runtime', 'FEED_403', 'HTTPError',
                           'GET falhou Authorization: Bearer %s' % seg,
                           agora=lambda: 1796013000, env=_env())
    assert reg['codigo'] == 'FEED_403' and reg['contagem'] >= 1
    assert 'cache' in reg['solucao']
    local = json.loads((tmp_path / 'errors.jsonl').read_text().splitlines()[0])
    assert seg not in json.dumps(local)
    # lado relay: o drenador existente envia a linha para odt_erros
    linhas = drenar_erros(tmp_path, {'erros': 0}, agora=lambda: 1796013000)
    assert len(linhas) == 1
    r = linhas[0]
    assert r['papel'] == 'FEED_403' and r['modelo'] == 'news_runtime'
    assert 'SOLUCAO:' in r['corpo'] and seg not in r['corpo']


def test_codigo_desconhecido_tem_solucao_generica(tmp_path):
    reg = el.registra_erro(tmp_path, 'x', 'CODIGO_NOVO', env=_env())
    assert reg['solucao'] == el.SOLUCAO_GENERICA
    assert el.solucao('RAM_ALTA') != el.SOLUCAO_GENERICA


def test_contagem_cresce_por_modulo_e_codigo(tmp_path):
    a = el.registra_erro(tmp_path, 'mod_cont', 'NET_DOWN', env=_env())
    b = el.registra_erro(tmp_path, 'mod_cont', 'NET_DOWN', env=_env())
    assert b['contagem'] == a['contagem'] + 1


def test_falha_de_escrita_vira_contador_e_nao_levanta(tmp_path):
    n0 = el.FALHAS['escrita']
    assert el.registra_erro(tmp_path / 'nao' / 'existe', 'm', 'NET_DOWN',
                            env=_env()) is None
    assert el.FALHAS['escrita'] == n0 + 1
