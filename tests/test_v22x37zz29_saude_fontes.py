import datetime as dt
import json

from engine.data import saude_fontes as sa

SEX = dt.datetime(2026, 11, 27, 12, 0, tzinfo=dt.timezone.utc).timestamp()


def test_ao_vivo_15min_com_mercado_aberto(tmp_path):
    sa.registra(tmp_path, 'feed', True, agora=SEX)
    assert sa.avalia(tmp_path, ['feed'], agora=SEX + 800)['feed']['estado'] == 'OK'
    assert sa.avalia(tmp_path, ['feed'], agora=SEX + 901)['feed']['estado'] == 'FALHA'
    # mercado fechado = sem alerta falso
    assert sa.avalia(tmp_path, ['feed'], agora=SEX + 9999,
                     mercado_aberto=False)['feed']['estado'] == 'OK'


def test_news_e_calendario_3h(tmp_path):
    sa.registra(tmp_path, 'news', True, agora=SEX)
    sa.registra(tmp_path, 'calendario', True, agora=SEX)
    r = sa.avalia(tmp_path, ['news', 'calendario'], agora=SEX + 10799,
                  mercado_aberto=False)
    assert r['news']['estado'] == 'OK'
    r = sa.avalia(tmp_path, ['news', 'calendario'], agora=SEX + 10801,
                  mercado_aberto=False)
    assert r['news']['estado'] == r['calendario']['estado'] == 'FALHA'


def test_diarias_2_dias_uteis_pula_fim_de_semana(tmp_path):
    sa.registra(tmp_path, 'vix', True, agora=SEX)  # sexta
    seg = SEX + 3 * 86400  # segunda: 1 dia util depois
    assert sa.avalia(tmp_path, ['vix'], agora=seg)['vix']['estado'] == 'OK'
    ter = SEX + 4 * 86400  # 2 dias uteis
    assert sa.avalia(tmp_path, ['vix'], agora=ter)['vix']['estado'] == 'OK'
    qua = SEX + 5 * 86400  # 3 dias uteis
    assert sa.avalia(tmp_path, ['vix'], agora=qua)['vix']['estado'] == 'FALHA'
    assert sa.dias_uteis_entre(SEX, SEX + 2 * 86400) == 0  # sex -> dom


def test_erro_depois_do_ok_e_atencao_e_sem_registro(tmp_path):
    sa.registra(tmp_path, 'dxy', True, agora=SEX)
    sa.registra(tmp_path, 'dxy', False, 'tick velho', agora=SEX + 5)
    r = sa.avalia(tmp_path, ['dxy', 'llm', 'news'], agora=SEX + 10)
    assert r['dxy']['estado'] == 'ATENCAO' and r['dxy']['erro'] == 'tick velho'
    assert r['llm']['estado'] == 'SEM_REGISTRO'
    assert any('dxy' in a for a in sa.alertas(r))
    sa.registra(tmp_path, 'dxy', True, agora=SEX + 20)
    assert sa.avalia(tmp_path, ['dxy'], agora=SEX + 21)['dxy']['estado'] == 'OK'


def test_registra_nunca_levanta_e_arquivo_corrompido(tmp_path):
    assert sa.registra(tmp_path, '', True) is False
    assert sa.registra(tmp_path, 'x', True, agora=float('nan')) is False
    (tmp_path / 'saude-fontes').mkdir()
    (tmp_path / 'saude-fontes' / 'saude_fontes.json').write_text('{lixo')
    assert sa.avalia(tmp_path, ['feed'])['feed']['estado'] in ('SEM_REGISTRO', 'OK')
    assert sa.registra(tmp_path, 'feed', True, agora=SEX) is True
    assert json.loads((tmp_path / 'saude-fontes' / 'saude_fontes.json').read_text())['feed']['ultimo_ok'] == SEX


def test_serie_diaria_alimenta_o_painel(tmp_path):
    import engine.data.stooq_fng as sf
    agora = 1796000000.0
    sf.serie_diaria(tmp_path, 'VIX', agora=agora, fetch_fn=lambda u, **k: None)
    r = sa.avalia(tmp_path, ['vix'], agora=agora + 1)
    assert r['vix']['estado'] == 'FALHA'
    csv = b'DATE,OPEN,HIGH,LOW,CLOSE\n11/25/2026,1,1,1,28.29\n11/26/2026,1,1,1,26.8\n'
    sf.serie_diaria(tmp_path / 'b', 'VIX', agora=agora, fetch_fn=lambda u, **k: csv)
    assert sa.avalia(tmp_path / 'b', ['vix'], agora=agora + 1)['vix']['estado'] == 'OK'
    # somente_cache nao registra nada
    def nulo(u, **k):
        return None
    nulo.somente_cache = True
    sf.serie_diaria(tmp_path / 'c', 'VIX', agora=agora, fetch_fn=nulo)
    assert sa.avalia(tmp_path / 'c', ['vix'], agora=agora)['vix']['estado'] == 'SEM_REGISTRO'


def test_fred_usa_ua_padrao_e_demais_usam_ua_do_robo():
    import engine.data.stooq_fng as sf
    assert sf._headers('https://fred.stlouisfed.org/graph/fredgraph.csv?id=VIXCLS') == {}
    assert sf._headers('https://cdn.cboe.com/x.csv') == {'User-Agent': sf._UA}
    assert sf._headers(None) == {'User-Agent': sf._UA}
