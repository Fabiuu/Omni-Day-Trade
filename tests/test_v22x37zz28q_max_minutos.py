from scripts.launcher_demo_continuo import resolve_max_minutes, ConfigContinuo


def test_default_legado_30():
    assert resolve_max_minutes(None, {}) == 30
    assert resolve_max_minutes(None, {'ODT_EPISODIO_MAX_MINUTOS': ''}) == 30
    assert ConfigContinuo.__dataclass_fields__['max_minutes'].default == 30


def test_env_60_opt_in():
    assert resolve_max_minutes(None, {'ODT_EPISODIO_MAX_MINUTOS': '60'}) == 60


def test_cli_explicito_manda_sobre_env():
    assert resolve_max_minutes(45, {'ODT_EPISODIO_MAX_MINUTOS': '60'}) == 45
    assert resolve_max_minutes(30, {}) == 30


def test_invalidos_fail_closed():
    for v in ('0', '61', '-1', 'abc', '30.5'):
        assert resolve_max_minutes(None, {'ODT_EPISODIO_MAX_MINUTOS': v}) is None
    assert resolve_max_minutes(0, {}) is None
    assert resolve_max_minutes(61, {}) is None
