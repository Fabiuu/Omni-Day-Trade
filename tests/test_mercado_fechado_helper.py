import json
import sys
from types import SimpleNamespace

sys.path.insert(0, '.')
import scripts.aceite_1_live_demo as mod

_mercado_fechado_provado = mod._mercado_fechado_provado
_feeds_sem_tick = mod._feeds_sem_tick


PARES_REAIS = (
    'frxAUDCAD',
    'frxAUDCHF',
    'frxAUDJPY',
    'frxAUDNZD',
    'frxAUDUSD',
    'frxEURAUD',
    'frxEURCAD',
    'frxEURCHF',
    'frxEURGBP',
    'frxEURJPY',
    'frxEURNZD',
    'frxEURUSD',
    'frxGBPAUD',
    'frxGBPCAD',
    'frxGBPCHF',
    'frxGBPJPY',
    'frxGBPNZD',
    'frxGBPUSD',
    'frxNZDJPY',
    'frxNZDUSD',
    'frxUSDCAD',
    'frxUSDCHF',
    'frxUSDJPY',
    'frxUSDMXN',
    'frxUSDPLN',
)


def test_mercado_fechado_provado_aceita_25_de_25():
    resultado = _mercado_fechado_provado(
        set(PARES_REAIS),
        list(PARES_REAIS),
        True,
        'unknown',
    )
    assert resultado is True


def test_mercado_fechado_provado_rejeita_24_de_25():
    pares_fechados = set(PARES_REAIS)
    pares_fechados.remove(PARES_REAIS[0])
    resultado = _mercado_fechado_provado(
        pares_fechados,
        list(PARES_REAIS),
        True,
        'unknown',
    )
    assert resultado is False


def test_mercado_fechado_provado_rejeita_conjunto_diferente_com_25():
    pares_fechados = set(PARES_REAIS[:-1])
    pares_fechados.add('frxXXXYYY')
    resultado = _mercado_fechado_provado(
        pares_fechados,
        list(PARES_REAIS),
        True,
        'unknown',
    )
    assert resultado is False


def test_mercado_fechado_provado_rejeita_par_extra_fechado():
    pares_fechados = set(PARES_REAIS)
    pares_fechados.add('frxXXXYYY')
    resultado = _mercado_fechado_provado(
        pares_fechados,
        list(PARES_REAIS),
        True,
        'unknown',
    )
    assert resultado is False


def test_mercado_fechado_provado_aceita_tamanho_menor_com_conjunto_igual():
    pares_feed = list(PARES_REAIS[:3])
    resultado = _mercado_fechado_provado(
        set(pares_feed),
        pares_feed,
        True,
        'unknown',
    )
    assert resultado is True


def test_mercado_fechado_provado_rejeita_probe_invalido():
    pares_fechados = set(PARES_REAIS)
    pares_feed = list(PARES_REAIS)
    assert _mercado_fechado_provado(
        pares_fechados,
        pares_feed,
        True,
        'open',
    ) is False
    assert _mercado_fechado_provado(
        pares_fechados,
        pares_feed,
        True,
        'closed',
    ) is False
    assert _mercado_fechado_provado(
        pares_fechados,
        pares_feed,
        True,
        None,
    ) is False
    assert _mercado_fechado_provado(
        pares_fechados,
        pares_feed,
        True,
        'UNKNOWN',
    ) is False


def test_mercado_fechado_provado_rejeita_sem_tick_invalido():
    pares_fechados = set(PARES_REAIS)
    pares_feed = list(PARES_REAIS)
    assert _mercado_fechado_provado(
        pares_fechados,
        pares_feed,
        False,
        'unknown',
    ) is False
    assert _mercado_fechado_provado(
        pares_fechados,
        pares_feed,
        1,
        'unknown',
    ) is False
    assert _mercado_fechado_provado(
        pares_fechados,
        pares_feed,
        None,
        'unknown',
    ) is False


def test_mercado_fechado_provado_rejeita_feed_e_fechados_vazios():
    resultado = _mercado_fechado_provado(
        set(),
        [],
        True,
        'unknown',
    )
    assert resultado is False


def test_mercado_fechado_provado_rejeita_entradas_invalidas_sem_levantar():
    resultado_lista = _mercado_fechado_provado(
        list(PARES_REAIS),
        list(PARES_REAIS),
        True,
        'unknown',
    )
    assert resultado_lista is False

    pares_fechados_invalidos = set(PARES_REAIS[:-1])
    pares_fechados_invalidos.add(1)
    resultado_elemento = _mercado_fechado_provado(
        pares_fechados_invalidos,
        list(PARES_REAIS),
        True,
        'unknown',
    )
    assert resultado_elemento is False

    resultado_feed_none = _mercado_fechado_provado(
        set(PARES_REAIS),
        None,
        True,
        'unknown',
    )
    assert resultado_feed_none is False

    resultado_tudo_none = _mercado_fechado_provado(
        None,
        None,
        None,
        None,
    )
    assert resultado_tudo_none is False


def test_feeds_sem_tick_aceita_todos_last_mono_none():
    feeds = {
        par: SimpleNamespace(last_mono=None)
        for par in PARES_REAIS
    }
    resultado = _feeds_sem_tick(feeds)
    assert resultado is True


def test_feeds_sem_tick_rejeita_last_mono_positivo():
    feeds = {
        par: SimpleNamespace(last_mono=None)
        for par in PARES_REAIS
    }
    feeds[PARES_REAIS[0]] = SimpleNamespace(last_mono=12.5)
    resultado = _feeds_sem_tick(feeds)
    assert resultado is False


def test_feeds_sem_tick_rejeita_zero_como_tick():
    feeds = {
        par: SimpleNamespace(last_mono=None)
        for par in PARES_REAIS
    }
    feeds[PARES_REAIS[0]] = SimpleNamespace(last_mono=0.0)
    resultado = _feeds_sem_tick(feeds)
    assert resultado is False


def test_feeds_sem_tick_rejeita_dict_vazio_e_none():
    assert _feeds_sem_tick({}) is False
    assert _feeds_sem_tick(None) is False


def test_feeds_sem_tick_rejeita_objeto_sem_atributo_last_mono():
    feeds = {
        PARES_REAIS[0]: SimpleNamespace(),
    }
    resultado = _feeds_sem_tick(feeds)
    assert resultado is False


def test_feeds_sem_tick_rejeita_none_e_objeto_sem_atributo_last_mono():
    feeds = {
        PARES_REAIS[0]: SimpleNamespace(last_mono=None),
        PARES_REAIS[1]: SimpleNamespace(),
    }
    resultado = _feeds_sem_tick(feeds)
    assert resultado is False


def _decida_ultima_linha(capsys):
    linhas = capsys.readouterr().err.splitlines()
    registro = json.loads(linhas[-1])
    return registro['mercado_fechado_decisao']


def _prepare_decisao():
    mod._MERCADO_FECHADO_PARES.clear()
    mod._MERCADO_FECHADO_PARES.update(PARES_REAIS)


def _feeds_sem_tick_para_decisao():
    return {
        par: SimpleNamespace(last_mono=None)
        for par in PARES_REAIS
    }


def test_mercado_fechado_decide_aceita_zero_ordens_probe_unknown(capsys):
    try:
        _prepare_decisao()
        feeds = _feeds_sem_tick_para_decisao()
        resultado = mod._mercado_fechado_decide(feeds, 'unknown', 0)
        assert resultado is True
        obj = _decida_ultima_linha(capsys)
        assert obj['decisao'] == 'market_closed'
        assert obj['orders_sent'] == 0
    finally:
        mod._mercado_fechado_reset()


def test_mercado_fechado_decide_rejeita_uma_ordem(capsys):
    try:
        _prepare_decisao()
        feeds = _feeds_sem_tick_para_decisao()
        resultado = mod._mercado_fechado_decide(feeds, 'unknown', 1)
        assert resultado is False
        obj = _decida_ultima_linha(capsys)
        assert obj['decisao'] == 'erro'
        assert obj['orders_sent'] == 1
    finally:
        mod._mercado_fechado_reset()


def test_mercado_fechado_decide_rejeita_ordens_none(capsys):
    try:
        _prepare_decisao()
        feeds = _feeds_sem_tick_para_decisao()
        resultado = mod._mercado_fechado_decide(feeds, 'unknown', None)
        assert resultado is False
        obj = _decida_ultima_linha(capsys)
        assert obj['decisao'] == 'erro'
        assert obj['orders_sent'] is None
    finally:
        mod._mercado_fechado_reset()


def test_mercado_fechado_decide_rejeita_ordens_false(capsys):
    try:
        _prepare_decisao()
        feeds = _feeds_sem_tick_para_decisao()
        resultado = mod._mercado_fechado_decide(feeds, 'unknown', False)
        assert resultado is False
        obj = _decida_ultima_linha(capsys)
        assert obj['decisao'] == 'erro'
        assert obj['orders_sent'] is False
    finally:
        mod._mercado_fechado_reset()


def test_mercado_fechado_decide_rejeita_set_incompleto(capsys):
    try:
        _prepare_decisao()
        mod._MERCADO_FECHADO_PARES.remove(PARES_REAIS[0])
        feeds = _feeds_sem_tick_para_decisao()
        resultado = mod._mercado_fechado_decide(feeds, 'unknown', 0)
        assert resultado is False
        obj = _decida_ultima_linha(capsys)
        assert obj['decisao'] == 'erro'
        assert obj['orders_sent'] == 0
    finally:
        mod._mercado_fechado_reset()
