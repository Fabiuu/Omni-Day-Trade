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


def test_feeds_sem_tick_aceita_objeto_sem_atributo_last_mono():
    feeds = {
        PARES_REAIS[0]: SimpleNamespace(),
    }
    resultado = _feeds_sem_tick(feeds)
    assert resultado is True
