"""bug 14: GDELT Events/GKG em FALHA e gdelt_doc FALHA por 429.

Events/GKG: o host de dados responde 301 de http para https e o
cliente nao segue redirect; com as URLs em http o ciclo inteiro
morria em HTTPStatusError sem gravar linha nenhuma. O lastupdate
segue listando os arquivos em http, entao a entrada normaliza o
host conhecido para https.

gdelt_doc: 429 com backoff e 'limitado', nunca FALHA. Com ultimo OK
velho a idade estourava o limiar e a fonte virava FALHA mesmo com o
servico coletando e respeitando o limite; 'limitado' recente vira
ATENCAO, e 'limitado' antigo volta a FALHA por idade.
"""
import json

from engine.data import gdelt_events as ge
from engine.data import saude_fontes as sf


def test_urls_gdelt_events_em_https():
    assert ge.LASTUPDATE_URL.startswith('https://data.gdeltproject.org/')
    assert ge.BASE_DOWNLOAD_URL.startswith('https://data.gdeltproject.org/')


def test_parse_lastupdate_normaliza_http_do_host_conhecido(tmp_path):
    conteudo = (
        '100 ' + 'a' * 32 + ' http://data.gdeltproject.org/gdeltv2/'
        '20261117120000.export.CSV.zip\n'
        '200 ' + 'b' * 32 + ' http://data.gdeltproject.org/gdeltv2/'
        '20261117120000.gkg.csv.zip\n'
        '300 ' + 'c' * 32 + ' http://example.com/gdeltv2/'
        '20261117120000.mentions.CSV.zip\n')
    client = ge.GdeltEventsClient(tmp_path / 'gdelt.sqlite')
    entries = client._parse_lastupdate(conteudo)
    por_tipo = {e.file_type: e.url for e in entries}
    assert por_tipo['events'].startswith(
        'https://data.gdeltproject.org/')
    assert por_tipo['gkg'].startswith('https://data.gdeltproject.org/')
    # host desconhecido nao e reescrito (fail-closed, sem inventar URL)
    assert por_tipo['mentions'] == (
        'http://example.com/gdeltv2/20261117120000.mentions.CSV.zip')


def _grava(tmp_path, doc):
    pasta = tmp_path / 'saude-fontes'
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / 'saude_fontes.json').write_text(json.dumps(doc),
                                             encoding='utf-8')


def test_limitado_recente_com_ok_velho_e_atencao_nao_falha(tmp_path):
    agora = 2_000_000.0
    _grava(tmp_path, {'gdelt_doc': {'ultimo_ok': agora - 14 * 3600,
                                    'ultimo_erro': agora - 60,
                                    'erro': 'limitado'}})
    out = sf.avalia(tmp_path, ('gdelt_doc',), agora=agora)
    assert out['gdelt_doc']['estado'] == 'ATENCAO'
    assert out['gdelt_doc']['erro'] == 'limitado'


def test_limitado_antigo_com_ok_velho_volta_a_falha(tmp_path):
    agora = 2_000_000.0
    _grava(tmp_path, {'gdelt_doc': {'ultimo_ok': agora - 14 * 3600,
                                    'ultimo_erro': agora - 4 * 3600,
                                    'erro': 'limitado'}})
    out = sf.avalia(tmp_path, ('gdelt_doc',), agora=agora)
    assert out['gdelt_doc']['estado'] == 'FALHA'


def test_limitado_no_futuro_nao_e_erro_novo(tmp_path):
    # erro com relogio adiantado nao sustenta ATENCAO nem perdoa a
    # idade: sem piso, t - ultimo_erro negativo passava no limiar.
    agora = 2_000_000.0
    _grava(tmp_path, {'gdelt_doc': {'ultimo_ok': agora - 14 * 3600,
                                    'ultimo_erro': agora + 3600,
                                    'erro': 'limitado'}})
    out = sf.avalia(tmp_path, ('gdelt_doc',), agora=agora)
    assert out['gdelt_doc']['estado'] == 'FALHA'


def test_erro_comum_recente_com_ok_velho_segue_falha(tmp_path):
    agora = 2_000_000.0
    _grava(tmp_path, {'gdelt_doc': {'ultimo_ok': agora - 14 * 3600,
                                    'ultimo_erro': agora - 60,
                                    'erro': 'http_500'}})
    out = sf.avalia(tmp_path, ('gdelt_doc',), agora=agora)
    assert out['gdelt_doc']['estado'] == 'FALHA'
