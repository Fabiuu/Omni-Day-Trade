import pytest
from engine.agents.forex_context_roles import atlas_context


@pytest.mark.parametrize(
    "symbol,proposed_direction,usd_return,expected_delta",
    [
        ("frxUSDJPY", "CALL", 0.01, 0.05),
        ("frxUSDJPY", "PUT", 0.01, -0.05),
        ("frxUSDJPY", "CALL", -0.01, -0.05),
        ("frxUSDJPY", "PUT", -0.01, 0.05),
        ("frxEURUSD", "CALL", 0.01, -0.05),
        ("frxEURUSD", "PUT", 0.01, 0.05),
        ("frxEURUSD", "CALL", -0.01, 0.05),
        ("frxEURUSD", "PUT", -0.01, -0.05),
    ],
)
def test_atlas_context_role(symbol, proposed_direction, usd_return, expected_delta):
    context = {
        "available": True,
        "label": "PROXY",
        "return": usd_return,
        "as_of_epoch": 100,
        "previous_epoch": 90,
    }
    result = atlas_context(
        enabled=True,
        usd_context=context,
        symbol=symbol,
        proposed_direction=proposed_direction,
        confidence=0.5,
        max_adjustment=0.05,
        as_of_epoch=100,
        max_age_s=60,
    )
    assert result["adjustment"] == pytest.approx(expected_delta)
    assert result["adjusted_confidence"] == pytest.approx(0.5 + expected_delta)
    assert result["direction"] is None
    assert result["role"] == "confidence_modifier"
    assert result["calibrated"] is False


def test_atlas_context_neutral_and_bounds():
    import pytest

    def call(**changes):
        defaults = {
            "enabled": True,
            "usd_context": {
                "available": True,
                "label": "PROXY",
                "return": 0.01,
                "as_of_epoch": 100,
                "previous_epoch": 90,
            },
            "symbol": "frxUSDJPY",
            "proposed_direction": "CALL",
            "confidence": 0.5,
            "max_adjustment": 0.05,
            "as_of_epoch": 100,
            "max_age_s": 60,
        }
        defaults.update(changes)
        return atlas_context(**defaults)

    results = []

    # Neutral symbols: zero adjustment
    for sym in ("frxEURGBP", "frxEURJPY", "R_100"):
        r = call(symbol=sym)
        assert r["adjustment"] == pytest.approx(0.0)
        assert r["adjusted_confidence"] == pytest.approx(0.5)
        results.append(r)

    # Disabled
    r = call(enabled=False)
    assert r["adjustment"] == pytest.approx(0.0)
    assert r["adjusted_confidence"] == pytest.approx(0.5)
    results.append(r)

    # usd_context None
    r = call(usd_context=None)
    assert r["adjustment"] == pytest.approx(0.0)
    assert r["adjusted_confidence"] == pytest.approx(0.5)
    results.append(r)

    # Caller as_of_epoch None
    r = call(as_of_epoch=None)
    assert r["adjustment"] == pytest.approx(0.0)
    assert r["adjusted_confidence"] == pytest.approx(0.5)
    results.append(r)

    # Stale source (caller epoch 200 > context 100 + max_age_s 60)
    r = call(as_of_epoch=200)
    assert r["adjustment"] == pytest.approx(0.0)
    assert r["adjusted_confidence"] == pytest.approx(0.5)
    results.append(r)

    # return = 0
    r = call(usd_context={"available": True, "label": "PROXY", "return": 0.0,
                          "as_of_epoch": 100, "previous_epoch": 90})
    assert r["adjustment"] == pytest.approx(0.0)
    assert r["adjusted_confidence"] == pytest.approx(0.5)
    results.append(r)

    # cap 0.02 yields 0.52, adjustment 0.02
    r = call(confidence=0.5, max_adjustment=0.02)
    assert r["adjustment"] == pytest.approx(0.02)
    assert r["adjusted_confidence"] == pytest.approx(0.52)
    results.append(r)

    # Confidence 0.99 CALL clamps at 1.0, actual adjustment 0.01
    r = call(confidence=0.99)
    assert r["adjustment"] == pytest.approx(0.01)
    assert r["adjusted_confidence"] == pytest.approx(1.0)
    results.append(r)

    # Confidence 0.01 PUT clamps at 0, actual adjustment -0.01
    r = call(confidence=0.01, proposed_direction="PUT")
    assert r["adjustment"] == pytest.approx(-0.01)
    assert r["adjusted_confidence"] == pytest.approx(0.0)
    results.append(r)

    # Final invariant loop
    for r in results:
        assert r["direction"] is None
        assert r["calibrated"] is False
        assert 0.0 <= r["adjusted_confidence"] <= 1.0

    # ValueError cases
    with pytest.raises(ValueError):
        call(confidence=True)
    with pytest.raises(ValueError):
        call(max_adjustment=0.06)
    with pytest.raises(ValueError):
        call(enabled=1)


def _usd(ret=0.001):
    return {"available": True, "label": "PROXY", "return": ret,
            "as_of_epoch": 100, "previous_epoch": 90}


def test_atlas_indices_default_byte_identico():
    # sem kwargs indices = comportamento legado EXATO
    base = atlas_context(enabled=True, usd_context=_usd(),
                         symbol="frxUSDJPY", proposed_direction="CALL",
                         confidence=0.5, max_adjustment=0.05,
                         as_of_epoch=100, max_age_s=60)
    com = atlas_context(enabled=True, usd_context=_usd(),
                        symbol="frxUSDJPY", proposed_direction="CALL",
                        confidence=0.5, max_adjustment=0.05,
                        as_of_epoch=100, max_age_s=60,
                        indices_context=None, indices_peso=None)
    assert base == com
    assert base["adjustment"] == pytest.approx(0.05)
    assert base["reason"] == "aligned"


def test_atlas_indices_soma_dentro_do_teto():
    import math
    # USD alinha CALL (+0.05) e indices risk-on (score +1 = dolar
    # fraco; USD na base alinha PUT = -parte): soma parcial, teto ok
    r = atlas_context(enabled=True, usd_context=_usd(),
                      symbol="frxUSDJPY", proposed_direction="CALL",
                      confidence=0.5, max_adjustment=0.05,
                      as_of_epoch=100, max_age_s=60,
                      indices_context={"score": 1.0},
                      indices_peso=0.3)
    esperado = 0.05 - (1.0 * 0.3 * 0.05)
    assert r["requested_adjustment"] == pytest.approx(esperado)
    # usd domina = reason segue 'aligned'
    assert r["reason"] == "aligned"
    # score invalido = ignorado (legado)
    for ruim in ({"score": 2.0}, {"score": "alto"}, {}, None):
        r2 = atlas_context(enabled=True, usd_context=_usd(),
                           symbol="frxUSDJPY", proposed_direction="CALL",
                           confidence=0.5, max_adjustment=0.05,
                           as_of_epoch=100, max_age_s=60,
                           indices_context=ruim)
        assert r2["adjustment"] == pytest.approx(0.05)


def test_atlas_indices_reason_e_clamp_teto():
    # USD neutro (usd_flat) + indices fortes = reason indices_* e
    # ajuste so da parte indices, SEMPRE <= teto 0.05
    r = atlas_context(enabled=True, usd_context=_usd(0.0),
                      symbol="frxEURUSD", proposed_direction="CALL",
                      confidence=0.5, max_adjustment=0.05,
                      as_of_epoch=100, max_age_s=60,
                      indices_context={"score": 1.0},
                      indices_peso=0.3)
    assert r["reason"] == "indices_aligned"
    assert abs(r["requested_adjustment"]) <= 0.05
    assert r["requested_adjustment"] == pytest.approx(0.015)
    # oposto: risk-on com USD na ponta alinha CALL; proposto PUT =
    # indices_opposed
    r2 = atlas_context(enabled=True, usd_context=_usd(0.0),
                       symbol="frxEURUSD", proposed_direction="PUT",
                       confidence=0.5, max_adjustment=0.05,
                       as_of_epoch=100, max_age_s=60,
                       indices_context={"score": 1.0},
                       indices_peso=0.3)
    assert r2["reason"] == "indices_opposed"
    assert r2["requested_adjustment"] == pytest.approx(-0.015)
    # USD e indices no MESMO lado: soma NUNCA passa do teto
    r3 = atlas_context(enabled=True, usd_context=_usd(-0.01),
                       symbol="frxEURUSD", proposed_direction="CALL",
                       confidence=0.5, max_adjustment=0.05,
                       as_of_epoch=100, max_age_s=60,
                       indices_context={"score": 1.0},
                       indices_peso=0.3)
    assert r3["requested_adjustment"] == pytest.approx(0.05)
    assert r3["adjustment"] <= 0.05 + 1e-12
    # peso fora da faixa = neutro 0.15
    r4 = atlas_context(enabled=True, usd_context=_usd(0.0),
                       symbol="frxEURUSD", proposed_direction="CALL",
                       confidence=0.5, max_adjustment=0.05,
                       as_of_epoch=100, max_age_s=60,
                       indices_context={"score": 1.0},
                       indices_peso=9.9)
    assert r4["requested_adjustment"] == pytest.approx(0.0075)
