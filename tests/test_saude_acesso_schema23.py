"""/saude aceita schema 1, 2 e 3 do watchdog; so schema desconhecido (ou
campo invalido) = formato_invalido. O leitor antigo continua intacto."""
import json

from engine.data import saude_fontes as sf

T = 1_800_000_000.0


def _d(**k):
    d = dict(schema=2, ts=T - 30, via='direct', ok=True, quedas=1,
             ultima_queda_ts=None)
    d.update(k)
    return d


def _w(tmp_path, d):
    p = tmp_path / 'w.json'
    p.write_text(json.dumps(d), encoding='utf-8')
    return p


def test_schema_1_2_3_ok(tmp_path):
    for sch in (1, 2, 3):
        r = sf.avalia_acesso_host(_w(tmp_path, _d(schema=sch)),
                                            agora=T)
        assert r['estado'] == 'OK' and r['erro'] is None


def test_schema_2_unreachable_e_atencao_nao_formato_invalido(tmp_path):
    r = sf.avalia_acesso_host(
        _w(tmp_path, _d(via='unreachable', ok=False)), agora=T)
    assert r['estado'] == 'ATENCAO' and r['erro'] == 'sem_acesso'


def test_schema_1_nao_aceita_unreachable(tmp_path):
    r = sf.avalia_acesso_host(
        _w(tmp_path, _d(schema=1, via='unreachable', ok=False)), agora=T)
    assert r['estado'] == 'FALHA' and r['erro'] == 'formato_invalido'


def test_schema_desconhecido_e_campos_ruins_sao_formato_invalido(tmp_path):
    for ruim in (_d(schema=4), _d(schema=0), _d(schema='2'), _d(schema=True),
                 _d(via='x'), _d(quedas=-1), _d(ok='sim'), _d(ts=True),
                 _d(ultima_queda_ts='ontem')):
        r = sf.avalia_acesso_host(_w(tmp_path, ruim), agora=T)
        assert r['estado'] == 'FALHA' and r['erro'] == 'formato_invalido', ruim


def test_velho_ausente_e_grande(tmp_path):
    r = sf.avalia_acesso_host(_w(tmp_path, _d(ts=T - 901)), agora=T)
    assert r['erro'] == 'watchdog_parado'
    assert sf.avalia_acesso_host(
        tmp_path / 'x.json', agora=T)['erro'] == 'sem_registro'
    (tmp_path / 'g.json').write_text(' ' * 5000)
    assert sf.avalia_acesso_host(
        tmp_path / 'g.json', agora=T)['erro'] == 'arquivo_grande'


def test_painel_saude_usa_o_leitor_unico(tmp_path):
    p = _w(tmp_path, _d(schema=2))
    assert sf.painel_saude(tmp_path, p, agora=T)['acesso_host']['estado'] \
        == 'OK'
    assert not hasattr(sf, 'avalia_acesso_host_multi')
