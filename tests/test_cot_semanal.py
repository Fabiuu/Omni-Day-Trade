"""COT semanal (CFTC Legacy Futures Only): parse, calendario x Last-Modified,
validade 8 dias, 1 fetch/dia, saude 'cot', fail-closed. Sem rede."""
import json
from pathlib import Path

import engine.data.cot_semanal as C
from engine.data import saude_fontes as SF

CORPO = (Path(__file__).parent / 'data_cot'
         / 'deafut_amostra_20261117.txt').read_bytes()
LM = 'Fri, 20 Nov 2026, 20:27:45 GMT'.replace('2026,', '2026')
PUB = 1795206600.0              # 2026-11-20 15:30 ET
DEPOIS = PUB + 3600.0 * 5       # sexta 20:30 ET


def test_parse_8_contratos_e_net_e_variacao():
    d = C.parse_deafut(CORPO)
    assert d['as_of'] == '2026-11-17'
    assert sorted(d['contratos']) == ['AUD', 'CAD', 'CHF', 'DXY', 'EUR',
                                     'GBP', 'JPY', 'NZD']
    e = d['contratos']['EUR']
    assert e['net'] == e['long'] - e['short'] == -142710
    assert e['var_semanal'] == -6314 and e['net_anterior'] == -142710 + 6314


def test_contrato_ausente_fica_de_fora_sem_inventar():
    linhas = [l for l in CORPO.decode().splitlines() if '"NZ DOLLAR' not in l]
    d = C.parse_deafut('\n'.join(linhas))
    assert 'NZD' not in d['contratos'] and len(d['contratos']) == 7


def test_nome_que_nao_confere_com_o_codigo_fica_de_fora():
    txt = CORPO.decode().replace('"EURO FX - ', '"OUTRA COISA - ')
    assert 'EUR' not in C.parse_deafut(txt)['contratos']


def test_linha_malformada_ou_vazio():
    assert C.parse_deafut(b'') is None
    assert C.parse_deafut('a,b,c\n') is None
    assert C.parse_deafut(b'\xff\xfe') is None


def test_published_at_cruza_calendario_e_last_modified():
    assert C.published_at('2026-11-17', 'Fri, 20 Nov 2026 20:27:45 GMT') == PUB
    # divergencia > 1 dia: fail-closed
    assert C.published_at('2026-11-17', 'Mon, 23 Nov 2026 20:27:45 GMT') is None
    assert C.published_at('2026-11-17', None) is None
    assert C.published_at('2026-11-17', 'lixo') is None
    # calendario nao cobre
    assert C.published_at('2027-03-02', 'Fri, 05 Mar 2027 20:27:45 GMT') is None


def test_feriado_usa_a_data_adiada_do_calendario():
    # as_of 24/11: liberacao adiada para 30/11 (nao sexta 27)
    esperado = C.liberacao_esperada('2026-11-24')
    import datetime as dt
    assert dt.datetime.fromtimestamp(esperado, dt.timezone.utc).date().isoformat() == '2026-11-30'


def test_monta_rejeita_publicacao_no_futuro_e_divergente():
    lm = 'Fri, 20 Nov 2026 20:27:45 GMT'
    assert C.monta(CORPO, lm, DEPOIS)['published_at'] == PUB
    assert C.monta(CORPO, lm, PUB - 86400 * 3) is None
    assert C.monta(CORPO, 'Mon, 23 Nov 2026 20:27:45 GMT', DEPOIS) is None


def _fetch(corpo=CORPO, lm='Fri, 20 Nov 2026 20:27:45 GMT'):
    return lambda: (corpo, lm)


def test_atualiza_grava_atomico_e_marca_saude_ok(tmp_path):
    doc = C.atualiza(tmp_path, agora=DEPOIS, fetch_fn=_fetch())
    assert doc and doc['as_of'] == '2026-11-17'
    assert C.carrega(tmp_path, agora=DEPOIS)['contratos']['EUR']['net'] == -142710
    av = SF.avalia(tmp_path, ('cot',), agora=DEPOIS)
    assert av['cot']['estado'] == 'OK'


def test_antes_da_liberacao_nao_busca(tmp_path):
    chamou = []
    C.atualiza(tmp_path, agora=PUB - 3600,
               fetch_fn=lambda: chamou.append(1) or (CORPO, 'x'),
               calendario=('2026-11-20',))
    assert chamou == []


def test_um_fetch_por_dia(tmp_path):
    n = []

    def f():
        n.append(1)
        return None  # falha
    C.atualiza(tmp_path, agora=DEPOIS, fetch_fn=f)
    C.atualiza(tmp_path, agora=DEPOIS + 3600, fetch_fn=f)   # < 20 h: nao tenta
    assert len(n) == 1
    C.atualiza(tmp_path, agora=DEPOIS + 21 * 3600, fetch_fn=f)  # >= 20 h
    assert len(n) == 2


def test_nao_rebusca_depois_de_cobrir_a_liberacao(tmp_path):
    n = []
    C.atualiza(tmp_path, agora=DEPOIS, fetch_fn=_fetch())
    C.atualiza(tmp_path, agora=DEPOIS + 30 * 3600,
               fetch_fn=lambda: n.append(1) or (CORPO, 'x'))
    assert n == []


def test_falha_preserva_o_arquivo_anterior_e_marca_erro(tmp_path):
    C.atualiza(tmp_path, agora=DEPOIS, fetch_fn=_fetch())
    antes = (tmp_path / 'cot' / 'cot_semanal.json').read_bytes()
    C.atualiza(tmp_path, agora=DEPOIS + 25 * 3600, forca=True,
               fetch_fn=_fetch(b'lixo', 'x'))
    assert (tmp_path / 'cot' / 'cot_semanal.json').read_bytes() == antes
    av = SF.avalia(tmp_path, ('cot',), agora=DEPOIS + 25 * 3600)
    assert av['cot']['estado'] == 'ATENCAO'


def test_validade_com_feriado_ate_11_dias(tmp_path):
    C.atualiza(tmp_path, agora=DEPOIS, fetch_fn=_fetch())
    assert C.carrega(tmp_path, agora=PUB +  7.9 * 86400)
    assert C.carrega(tmp_path, agora=PUB + 11.1 * 86400) is None
    assert C.cot_texto(C.carrega(tmp_path, agora=PUB + 11.1 * 86400)) == ''


def test_saude_cot_limite_de_11_dias(tmp_path):
    SF.registra(tmp_path, 'cot', True, None, agora=PUB)
    assert SF.avalia(tmp_path, ('cot',), agora=PUB + 7 * 86400)['cot']['estado'] == 'OK'
    assert SF.avalia(tmp_path, ('cot',), agora=PUB + 12 * 86400)['cot']['estado'] == 'FALHA'
    assert 'cot' in SF.FONTES_PAINEL


def test_texto_informativo_sem_gate():
    t = C.cot_texto(C.monta(CORPO, 'Fri, 20 Nov 2026 20:27:45 GMT', DEPOIS))
    assert 'INFORMATIVO' in t and 'nao e gatilho' in t
    assert 'EUR vendido liq -142710' in t and 'DXY' in t
    assert C.cot_texto(None) == ''
