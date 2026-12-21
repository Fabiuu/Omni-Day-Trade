"""Tests for parse_directional_json strict schema validation."""
import json
import pytest

from engine.agents.llm import FakeLlmClient, parse_directional_json, parse_vote_json


class TestParseDirectionalJson:
    """Strict parser for directional JSON (CALL/PUT)."""

    def test_valid_call(self):
        response = '{"direction": "CALL", "confidence": 0.85, "rationale": "strong trend"}'
        result = parse_directional_json(response)
        assert result == {"direction": "CALL", "confidence": 0.85, "rationale": "strong trend"}

    def test_valid_put(self):
        response = '{"direction": "PUT", "confidence": 0.6, "rationale": "resistance hit"}'
        result = parse_directional_json(response)
        assert result == {"direction": "PUT", "confidence": 0.6, "rationale": "resistance hit"}

    def test_confidence_int_zero(self):
        response = '{"direction": "CALL", "confidence": 0, "rationale": "minimal"}'
        result = parse_directional_json(response)
        assert result["confidence"] == 0.0

    def test_confidence_int_one(self):
        response = '{"direction": "PUT", "confidence": 1, "rationale": "max"}'
        result = parse_directional_json(response)
        assert result["confidence"] == 1.0

    def test_confidence_float_precision(self):
        response = '{"direction": "CALL", "confidence": 0.123456789, "rationale": "precise"}'
        result = parse_directional_json(response)
        assert abs(result["confidence"] - 0.123456789) < 1e-10

    def test_rationale_max_500_chars(self):
        rationale = "x" * 500
        response = json.dumps({"direction": "CALL", "confidence": 0.5, "rationale": rationale})
        result = parse_directional_json(response)
        assert len(result["rationale"]) == 500

    def test_reject_direction_wait(self):
        response = '{"direction": "WAIT", "confidence": 0.5, "rationale": "wait"}'
        with pytest.raises(ValueError, match="direction deve ser CALL, PUT ou ESPERAR"):
            parse_directional_json(response)

    def test_reject_direction_buy(self):
        response = '{"direction": "BUY", "confidence": 0.5, "rationale": "buy"}'
        with pytest.raises(ValueError, match="direction deve ser CALL, PUT ou ESPERAR"):
            parse_directional_json(response)

    def test_reject_direction_sell(self):
        response = '{"direction": "SELL", "confidence": 0.5, "rationale": "sell"}'
        with pytest.raises(ValueError, match="direction deve ser CALL, PUT ou ESPERAR"):
            parse_directional_json(response)

    def test_reject_direction_lowercase(self):
        response = '{"direction": "call", "confidence": 0.5, "rationale": "lower"}'
        with pytest.raises(ValueError, match="direction deve ser CALL, PUT ou ESPERAR"):
            parse_directional_json(response)

    def test_reject_confidence_bool_true(self):
        response = '{"direction": "CALL", "confidence": true, "rationale": "bool"}'
        with pytest.raises(ValueError, match="confidence deve ser número"):
            parse_directional_json(response)

    def test_reject_confidence_bool_false(self):
        response = '{"direction": "CALL", "confidence": false, "rationale": "bool"}'
        with pytest.raises(ValueError, match="confidence deve ser número"):
            parse_directional_json(response)

    def test_reject_confidence_negative(self):
        response = '{"direction": "CALL", "confidence": -0.1, "rationale": "neg"}'
        with pytest.raises(ValueError, match="confidence fora do intervalo"):
            parse_directional_json(response)

    def test_reject_confidence_above_one(self):
        response = '{"direction": "CALL", "confidence": 1.1, "rationale": "high"}'
        with pytest.raises(ValueError, match="confidence fora do intervalo"):
            parse_directional_json(response)

    def test_reject_confidence_nan(self):
        response = '{"direction": "CALL", "confidence": NaN, "rationale": "nan"}'
        with pytest.raises(ValueError):
            parse_directional_json(response)

    def test_reject_confidence_inf(self):
        response = '{"direction": "CALL", "confidence": Infinity, "rationale": "inf"}'
        with pytest.raises(ValueError):
            parse_directional_json(response)

    def test_reject_rationale_empty(self):
        response = '{"direction": "CALL", "confidence": 0.5, "rationale": ""}'
        with pytest.raises(ValueError, match="rationale inválida"):
            parse_directional_json(response)

    def test_reject_rationale_too_long(self):
        rationale = "x" * 501
        response = json.dumps({"direction": "CALL", "confidence": 0.5, "rationale": rationale})
        with pytest.raises(ValueError, match="rationale inválida"):
            parse_directional_json(response)

    def test_reject_rationale_not_string(self):
        response = '{"direction": "CALL", "confidence": 0.5, "rationale": 123}'
        with pytest.raises(ValueError, match="rationale inválida"):
            parse_directional_json(response)

    def test_reject_extra_key_approve(self):
        response = '{"direction": "CALL", "confidence": 0.5, "rationale": "ok", "approve": true}'
        with pytest.raises(ValueError, match="chaves inválidas"):
            parse_directional_json(response)

    def test_reject_extra_key_stake(self):
        response = '{"direction": "CALL", "confidence": 0.5, "rationale": "ok", "stake": 10}'
        with pytest.raises(ValueError, match="chaves inválidas"):
            parse_directional_json(response)

    def test_reject_extra_key_duration(self):
        response = '{"direction": "CALL", "confidence": 0.5, "rationale": "ok", "duration": 60}'
        with pytest.raises(ValueError, match="chaves inválidas"):
            parse_directional_json(response)

    def test_reject_missing_direction(self):
        response = '{"confidence": 0.5, "rationale": "missing dir"}'
        with pytest.raises(ValueError, match="chaves inválidas"):
            parse_directional_json(response)

    def test_reject_missing_confidence(self):
        response = '{"direction": "CALL", "rationale": "missing conf"}'
        with pytest.raises(ValueError, match="chaves inválidas"):
            parse_directional_json(response)

    def test_reject_missing_rationale(self):
        response = '{"direction": "CALL", "confidence": 0.5}'
        with pytest.raises(ValueError, match="chaves inválidas"):
            parse_directional_json(response)

    def test_reject_bad_json(self):
        response = '{"direction": "CALL", "confidence": 0.5, "rationale": }'
        with pytest.raises(ValueError, match="JSON inválido"):
            parse_directional_json(response)

    def test_reject_trailing_text(self):
        response = '{"direction": "CALL", "confidence": 0.5, "rationale": "ok"} extra'
        with pytest.raises(ValueError, match="JSON inválido"):
            parse_directional_json(response)

    def test_reject_duplicate_keys(self):
        response = '{"direction": "CALL", "confidence": 0.5, "rationale": "a", "rationale": "b"}'
        with pytest.raises(ValueError, match="JSON inválido"):
            parse_directional_json(response)

    def test_reject_not_object(self):
        response = '["CALL", 0.5, "rationale"]'
        with pytest.raises(ValueError, match="resposta não é objeto JSON"):
            parse_directional_json(response)

    def test_reject_nested_object(self):
        response = '{"direction": "CALL", "confidence": 0.5, "rationale": {"nested": "obj"}}'
        with pytest.raises(ValueError, match="rationale inválida"):
            parse_directional_json(response)

    def test_reject_response_over_4096_chars(self):
        rationale = "x" * 4100
        response = json.dumps({"direction": "CALL", "confidence": 0.5, "rationale": rationale})
        assert len(response) > 4096
        with pytest.raises(ValueError, match="resposta excede tamanho máximo"):
            parse_directional_json(response)

    def test_valid_response_at_4096_chars(self):
        # rationale max 500 chars, so response well under 4096
        rationale = "x" * 500
        response = json.dumps({"direction": "CALL", "confidence": 0.5, "rationale": rationale})
        assert len(response) <= 4096
        result = parse_directional_json(response)
        assert result["direction"] == "CALL"


class TestFakeLlmClientWithDirectionalParser:
    """Integration: FakeLlmClient returns JSON, parser validates."""

    @pytest.mark.asyncio
    async def test_fake_client_returns_valid_call_then_parse(self):
        client = FakeLlmClient(response='{"direction": "CALL", "confidence": 0.75, "rationale": "breakout"}')
        response = await client.complete("system", "user", "model")
        result = parse_directional_json(response)
        assert result["direction"] == "CALL"
        assert result["confidence"] == 0.75
        assert result["rationale"] == "breakout"

    @pytest.mark.asyncio
    async def test_fake_client_returns_valid_put_then_parse(self):
        client = FakeLlmClient(response='{"direction": "PUT", "confidence": 0.65, "rationale": "rejection"}')
        response = await client.complete("system", "user", "model")
        result = parse_directional_json(response)
        assert result["direction"] == "PUT"
        assert result["confidence"] == 0.65
        assert result["rationale"] == "rejection"

    @pytest.mark.asyncio
    async def test_fake_client_invalid_json_raises_in_parser(self):
        client = FakeLlmClient(response='not json')
        response = await client.complete("system", "user", "model")
        with pytest.raises(ValueError, match="JSON inválido"):
            parse_directional_json(response)

    @pytest.mark.asyncio
    async def test_fake_client_extra_keys_rejected(self):
        client = FakeLlmClient(response='{"direction": "CALL", "confidence": 0.5, "rationale": "ok", "approve": true}')
        response = await client.complete("system", "user", "model")
        with pytest.raises(ValueError, match="chaves inválidas"):
            parse_directional_json(response)


class TestLegacyParseVoteJsonStillWorks:
    """Ensure parse_vote_json behavior unchanged."""

    def test_parse_vote_json_extracts_first_object(self):
        response = 'prefix {"approve": true, "confidence": 0.7, "rationale": "good"} suffix'
        result = parse_vote_json(response)
        assert result == {"approve": True, "confidence": 0.7, "rationale": "good"}

    def test_parse_vote_json_handles_nested_braces(self):
        # parse_vote_json extracts FIRST valid JSON object
        response = '{"approve": true, "confidence": 0.8, "rationale": "real"} {"ignore": {"approve": false}}'
        result = parse_vote_json(response)
        assert result["approve"] is True
        assert result["confidence"] == 0.8

    def test_parse_vote_json_raises_on_no_object(self):
        response = 'no json here'
        with pytest.raises(ValueError, match="resposta sem objeto JSON válido"):
            parse_vote_json(response)

    def test_parse_vote_json_returns_dict_with_approve_confidence_rationale(self):
        response = '{"approve": false, "confidence": 0.3, "rationale": "weak"}'
        result = parse_vote_json(response)
        assert set(result.keys()) == {"approve", "confidence", "rationale"}
        assert result["approve"] is False
        assert isinstance(result["confidence"], float)
        assert isinstance(result["rationale"], str)


@pytest.mark.parametrize('value',[None,1,True,{},[]])
def test_nonstring_input_rejected(value):
    with pytest.raises(ValueError):parse_directional_json(value)


def test_huge_integer_confidence_rejected_without_overflow():
    import json
    response=json.dumps(dict(direction='CALL',confidence=10**1000,rationale='fixture'))
    with pytest.raises(ValueError,match='confidence fora do intervalo'):
        parse_directional_json(response)
