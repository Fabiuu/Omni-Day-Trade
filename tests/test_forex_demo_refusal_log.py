"""Testes do registro offline de recusas DEMO (default OFF, codigos fixos)."""
import pytest

from engine.application.forex_demo_refusal_log import (
    DemoRefusalLog,
    create_demo_refusal_log,
)


def test_factory_off_and_strict_boolean():
    assert create_demo_refusal_log() is None
    assert create_demo_refusal_log(enabled=False) is None
    with pytest.raises(ValueError):
        create_demo_refusal_log(enabled=1)
    with pytest.raises(ValueError):
        create_demo_refusal_log(enabled='true')
    log = create_demo_refusal_log(enabled=True)
    assert type(log) is DemoRefusalLog
    assert log.authority == 'none'


def test_record_and_summary_sorted_counts():
    log = create_demo_refusal_log(enabled=True)
    assert log.summary() == {}
    assert log.total() == 0
    log.record(reason='buy_flag_disabled')
    log.record(reason='account_mismatch')
    log.record(reason='buy_flag_disabled')
    log.record(reason='stop_bridge_error')
    log.record(reason='account_mismatch')
    assert log.total() == 5
    assert log.summary() == {
        'account_mismatch': 2,
        'buy_flag_disabled': 2,
        'stop_bridge_error': 1,
    }
    assert list(log.summary().keys()) == sorted(log.summary().keys())


def test_summary_returns_fresh_dict():
    log = create_demo_refusal_log(enabled=True)
    log.record(reason='buy_flag_disabled')
    snap = log.summary()
    snap['injected'] = 99
    assert log.summary() == {'buy_flag_disabled': 1}


def test_only_fixed_reason_codes():
    log = create_demo_refusal_log(enabled=True)
    for bad in ('', 'Livre texto', 'com-espaco aqui', 'UPPER', 'x' * 65,
                'com.ponto', 'com:dois', 123, None, b'bytes', 'ca\xf3'):
        with pytest.raises(ValueError):
            log.record(reason=bad)
    assert log.total() == 0
    log.record(reason='a' * 64)
    log.record(reason='snake_case_ok_123')
    assert log.total() == 2


def test_capacity_bounded():
    # v22x4 (decisão registrada): o teto NAO derruba mais o runner — ao
    # bater 4096 o log consolida (fold) e segue registrando, com
    # summary/total exatos e sem excecao.
    log = create_demo_refusal_log(enabled=True)
    for _ in range(4096):
        log.record(reason='buy_flag_disabled')
    assert log.total() == 4096
    log.record(reason='buy_flag_disabled')
    assert log.total() == 4097
    assert log.summary() == {'buy_flag_disabled': 4097}
    for _ in range(9000):
        log.record(reason='feed_reconnect')
    assert log.total() == 4097 + 9000
    assert log.summary() == {'buy_flag_disabled': 4097,
                             'feed_reconnect': 9000}


def test_no_io_and_no_identifiers():
    # O log nao aceita nada alem do codigo: nao ha parametros de payload,
    # conta, path ou mensagem. Assinatura record aceita apenas reason.
    import inspect

    sig = inspect.signature(DemoRefusalLog.record)
    assert list(sig.parameters) == ['self', 'reason']
    sig_init = inspect.signature(DemoRefusalLog.__init__)
    assert list(sig_init.parameters) == ['self']
