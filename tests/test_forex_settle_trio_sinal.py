import pytest  # noqa: F401

from engine.application.forex_settle_trio import derive_settle_trio


def _derive(status, profit):
    return derive_settle_trio(
        intent_key='key', contract_id=555, status=status, is_sold=True,
        profit=profit, sell_time=1700000121,
    )


def test_won_com_profit_negativo_vira_lost():
    result = _derive('won', -1)
    assert result['status'] == 'lost', f"status real: {result['status']!r}"
    assert result['profit'] == '-1', f"profit real: {result['profit']!r}"


def test_lost_com_profit_positivo_vira_won():
    result = _derive('lost', 1)
    assert result['status'] == 'won', f"status real: {result['status']!r}"
    assert result['profit'] == '1', f"profit real: {result['profit']!r}"


def test_won_com_profit_negativo_decimal_string():
    result_won = _derive('won', '-0.5')
    assert result_won['status'] == 'lost', f"status real: {result_won['status']!r}"
    assert result_won['profit'] == '-0.5', f"profit real: {result_won['profit']!r}"
    result_lost = _derive('lost', '0.5')
    assert result_lost['status'] == 'won', f"status real: {result_lost['status']!r}"
    assert result_lost['profit'] == '0.5', f"profit real: {result_lost['profit']!r}"


def test_sinal_concordante_nao_muda():
    cases = (
        ('won', 0.9, 'won'),
        ('lost', -0.5, 'lost'),
        ('sold', 0.5, 'won'),
        ('sold', -0.5, 'lost'),
        ('sold', 0, 'tie'),
    )
    for status, profit, expected in cases:
        result = _derive(status, profit)
        assert result['status'] == expected, (
            f"para {(status, profit)!r}, status real: {result['status']!r}"
        )


def test_resultado_mantem_chaves_exatas():
    result = _derive('won', -1)
    expected = {'profit', 'status', 'epoch', 'origin'}
    assert set(result) == expected, f"chaves reais: {set(result)!r}"


def test_won_com_profit_zero_vira_tie():
    result = _derive('won', 0)
    assert result['status'] == 'tie', f"status real: {result['status']!r}"
    assert result['profit'] == '0', f"profit real: {result['profit']!r}"


def test_lost_com_profit_zero_vira_tie():
    result = _derive('lost', 0)
    assert result['status'] == 'tie', f"status real: {result['status']!r}"
    assert result['profit'] == '0', f"profit real: {result['profit']!r}"
