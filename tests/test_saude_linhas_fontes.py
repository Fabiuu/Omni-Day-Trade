import json

from engine.data import saude_fontes as sa
from engine.data import saude_linhas_fontes as lf

T0 = 1795997440.0


def _news(tmp_path, srcs):
    d = tmp_path / 'news-runtime' / 'news'
    d.mkdir(parents=True)
    (d / 'news_runtime_status.json').write_text(json.dumps({'sources': srcs}))


def test_flag_off_painel_sem_linhas(tmp_path, monkeypatch):
    monkeypatch.delenv(lf.FLAG, raising=False)
    assert 'linhas_fontes' not in sa.painel_saude(tmp_path, agora=T0)


def test_flag_on_painel_traz_linhas(tmp_path, monkeypatch):
    monkeypatch.setenv(lf.FLAG, '1')
    r = sa.painel_saude(tmp_path, agora=T0)
    assert set(r['linhas_fontes']) >= {'bls', 'eurostat', 'fred', 'myfxbook',
                                       'nasdaq100', 'dax', 'boc', 'snb', 'boj',
                                       'rba', 'rbnz'}


def test_sem_registro_e_fail_closed(tmp_path):
    r = lf.linhas_fontes(tmp_path, agora=T0)
    for k in ('bls', 'eurostat', 'nasdaq100', 'dax', 'myfxbook', 'boc', 'rba'):
        assert r[k]['estado'] == 'SEM_REGISTRO', k
    assert r['myfxbook']['rotulo'] == 'contexto'


def test_rba_indisponivel_403_com_cobertura(tmp_path):
    _news(tmp_path, {'rba_media': {
        'status': 'latched_http_403', 'indisponivel': True,
        'indisponivel_motivo': 'latched_http_403',
        'cobertura_alternativa': 'ff_calendar_AUD', 'cobertura_eventos_aud': 4,
        'last_success': T0 - 100},
        'boc_press': {'status': 'ok', 'last_success': T0 - 60},
        'snb_news': {'status': 'latched_timeout', 'last_success': T0 - 60},
        'boj_whatsnew': {'status': 'ok', 'last_success': T0 - 99999}})
    r = lf.linhas_fontes(tmp_path, agora=T0)
    assert r['rba']['estado'] == 'INDISPONIVEL'
    assert r['rba']['texto'] == 'indisponivel 403 + cobertura ff_calendar (4 eventos AUD)'
    assert r['boc']['estado'] == 'OK'
    assert r['snb']['estado'] == 'FALHA'
    assert r['boj']['estado'] == 'FALHA'
    assert r['rbnz']['estado'] == 'SEM_REGISTRO'


def test_registro_ok_erro_e_atraso(tmp_path):
    sa.registra(tmp_path, 'bls', True, agora=T0)
    sa.registra(tmp_path, 'eurostat', True, agora=T0 - 20 * 86400)
    sa.registra(tmp_path, 'dax', False, 'sem_dado', agora=T0)
    r = lf.linhas_fontes(tmp_path, agora=T0 + 60)
    assert r['bls']['estado'] == 'OK'
    assert r['eurostat']['estado'] == 'FALHA'
    assert r['dax']['estado'] == 'FALHA'


def test_fred_e_reserva_fora_da_decisao(tmp_path):
    sa.registra(tmp_path, 'vix', True, agora=T0)
    sa.registra(tmp_path, 'dxy_diario', True, agora=T0)
    r = lf.linhas_fontes(tmp_path, agora=T0 + 60)['fred']
    assert r['rotulo'] == 'reserva' and r['fora_da_decisao'] is True
    assert r['estado'] == 'OK'


def test_nunca_levanta_com_json_quebrado(tmp_path):
    d = tmp_path / 'news-runtime' / 'news'
    d.mkdir(parents=True)
    (d / 'news_runtime_status.json').write_text('{quebrado')
    assert lf.linhas_fontes(tmp_path, agora=T0)['boc']['estado'] == 'SEM_REGISTRO'
