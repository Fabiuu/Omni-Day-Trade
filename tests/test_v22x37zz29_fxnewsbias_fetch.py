import json

from engine.data import fxnewsbias_fetch as fx
from engine.data import saude_fontes as sa

MOEDAS = ['USD', 'EUR', 'GBP', 'JPY', 'AUD', 'CAD', 'CHF', 'NZD']
T0 = 1796000000.0


def _corpo():
    return json.dumps({
        'schema': 'fxnb.sentiment.v1', 'generated_at': '2026-11-27T21:00:00Z',
        'delayed': True, 'delay_hours': 3,
        'attribution': {'required': True, 'text': 'Data by FXNewsBias',
                        'url': 'https://fxnewsbias.com'},
        'data': [{'currency': c, 'score': 50, 'bias': 'Neutral',
                  'updated_at': '2026-11-27T21:00:00Z'} for c in MOEDAS]}).encode()


def test_formato_do_parser_aceita_ou_o_teste_avisa():
    from engine.data.forex_sentiment import parse_fxnewsbias_json
    try:
        parse_fxnewsbias_json(_corpo().decode(), source_url=fx.URL)
    except Exception as e:  # formato real a confirmar com 1 GET do Driver
        raise AssertionError('fixture fora do schema do parser: %s' % e)


def test_ok_grava_atomico_registra_saude_e_nao_grava_chave(tmp_path):
    vistos = []

    def http(url, chave):
        vistos.append((url, chave))
        return 200, _corpo()
    r = fx.busca_e_grava(tmp_path, 'SEGREDO-TESTE', agora=T0, http=http,
                         work_root=tmp_path)
    assert r == 'ok' and vistos[0][0] == fx.URL and '?' not in vistos[0][0]
    assert (tmp_path / 'fxnewsbias.json').exists()
    for p in tmp_path.rglob('*'):
        if p.is_file():
            assert b'SEGREDO-TESTE' not in p.read_bytes()
    assert sa.avalia(tmp_path, ['fxnewsbias'], agora=T0 + 60)['fxnewsbias']['estado'] == 'OK'


def test_intervalo_3h_cooldown_401_e_invalido(tmp_path):
    n = []

    def ok(url, chave):
        n.append(1)
        return 200, _corpo()
    assert fx.busca_e_grava(tmp_path, 'k', agora=T0, http=ok) == 'ok'
    assert fx.busca_e_grava(tmp_path, 'k', agora=T0 + 3599, http=ok) == 'cedo'
    assert len(n) == 1
    assert fx.busca_e_grava(tmp_path, 'k', agora=T0 + 3 * 3600 + 1,
                            http=lambda u, c: (429, None)) == 'erro_http'
    assert fx.busca_e_grava(tmp_path, 'k', agora=T0 + 7 * 3600, http=ok) == 'cooldown'
    assert fx.busca_e_grava(tmp_path, 'k', agora=T0 + 10 * 3600,
                            http=lambda u, c: (200, b'{"x":1}')) == 'invalido'
    # arquivo bom anterior fica intacto no invalido
    assert json.loads((tmp_path / 'fxnewsbias.json').read_text())['schema'] == 'fxnb.sentiment.v1'


def test_sem_chave_e_rede_caida(tmp_path):
    assert fx.busca_e_grava(tmp_path, '', agora=T0) == 'sem_chave'
    assert fx.busca_e_grava(tmp_path, 'k', agora=T0,
                            http=lambda u, c: (0, None)) == 'erro_http'


def test_ciclo_le_chave_do_credential_manager_e_alerta_se_ausente(tmp_path):
    visto = []

    def getter(service, user):
        visto.append((service, user))
        return 'K-TESTE'
    r = fx.ciclo(tmp_path, tmp_path, agora=T0, getter=getter,
                 http=lambda u, c: (200, _corpo()) if c == 'K-TESTE' else (401, None))
    assert r == 'ok' and visto == [(fx.KEYRING_SERVICE, fx.KEYRING_USERNAME)]
    t2 = tmp_path / 'b'
    assert fx.ciclo(t2, t2, agora=T0, getter=lambda s, u: None) == 'sem_chave'
    a = sa.avalia(t2, ['fxnewsbias'], agora=T0 + 1)['fxnewsbias']
    assert a['estado'] == 'FALHA' and 'chave ausente' in a['erro']

    def boom(s, u):
        raise RuntimeError('sem keyring')
    assert fx.chave_credential_manager(getter=boom) is None


def test_resposta_real_20261127_passa_no_parser_e_no_fetcher(tmp_path):
    import pathlib
    from engine.data.forex_sentiment import parse_fxnewsbias_json
    corpo = (pathlib.Path(__file__).parent / 'fixtures'
             / 'fxnewsbias_real_20261127.json').read_bytes()
    p = parse_fxnewsbias_json(corpo.decode('utf-8'), source_url=fx.URL)
    assert p.delay_hours == 3
    assert fx.busca_e_grava(tmp_path, 'k', agora=T0,
                            http=lambda u, c: (200, corpo)) == 'ok'
    assert (tmp_path / 'fxnewsbias.json').read_bytes() == corpo
