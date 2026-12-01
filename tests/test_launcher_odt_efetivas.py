"""Boot seco: o launcher lista as ODT_* efetivas (flags novas sempre visiveis)."""
from scripts.launcher_demo_continuo import FLAGS_ODT_LOGAVEIS, odt_efetivas


def test_flags_novas_sempre_listadas_mesmo_ausentes():
    r = odt_efetivas({})
    for k in ('ODT_TRADING_TIMES_CHECK', 'ODT_ANTI_OVERFIT', 'ODT_APRENDIZADO_NUMERICO'):
        assert r[k] == 'ausente'


def test_valor_so_de_flag_logavel_resto_so_nome():
    r = odt_efetivas({'ODT_TRADING_TIMES_CHECK': '1', 'ODT_WORK_ROOT': 'C:/segredo/x',
                      'ODT_RELAY_HMAC_SECRET': 'abc', 'OUTRA': 'z'})
    assert r['ODT_TRADING_TIMES_CHECK'] == '1'
    assert r['ODT_WORK_ROOT'] == 'definida' and r['ODT_RELAY_HMAC_SECRET'] == 'definida'
    assert 'OUTRA' not in r
    assert 'segredo' not in str(r) and 'abc' not in str(r)


def test_logaveis_inclui_as_flags_do_checklist():
    assert {'ODT_TRADING_TIMES_CHECK', 'ODT_ANTI_OVERFIT'} <= set(FLAGS_ODT_LOGAVEIS)
