from __future__ import annotations

import math
import pytest

from engine.data.usd_proxy import usd_proxy_context


def _base_snapshot(epoch: int, prices: dict[str, float]) -> dict[str, dict[str, float | int]]:
    """Helper to create a valid snapshot dict."""
    return {pair: {"epoch": epoch, "close": price} for pair, price in prices.items()}


class TestUSDProxyContext:
    """Tests for usd_proxy_context function."""

    # Reference prices (arbitrary realistic forex levels)
    REF_PRICES = {
        "frxEURUSD": 1.0850,
        "frxUSDJPY": 149.50,
        "frxGBPUSD": 1.2650,
        "frxUSDCAD": 1.3550,
        "frxUSDCHF": 0.8950,
    }

    def test_positive_usd_strength_uniform_ratio(self):
        """All pairs move in USD-positive direction by same ratio."""
        # USD strengthens: EURUSD down, USDJPY up, GBPUSD down, USDCAD up, USDCHF up
        ratio = 1.001  # 0.1% USD strength
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = {
            "frxEURUSD": self.REF_PRICES["frxEURUSD"] / ratio,
            "frxUSDJPY": self.REF_PRICES["frxUSDJPY"] * ratio,
            "frxGBPUSD": self.REF_PRICES["frxGBPUSD"] / ratio,
            "frxUSDCAD": self.REF_PRICES["frxUSDCAD"] * ratio,
            "frxUSDCHF": self.REF_PRICES["frxUSDCHF"] * ratio,
        }
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)

        assert result is not None
        assert result["label"] == "PROXY"
        assert result["available"] is True
        assert result["previous_epoch"] == 1000
        assert result["as_of_epoch"] == 1001
        # log_return should be positive (USD strengthened)
        assert result["log_return"] > 0
        assert result["return"] > 0
        # Verify independent arithmetic
        expected_log_ret = 0.0
        for pair, weight in [
            ("frxEURUSD", -0.576),
            ("frxUSDJPY", 0.136),
            ("frxGBPUSD", -0.119),
            ("frxUSDCAD", 0.091),
            ("frxUSDCHF", 0.036),
        ]:
            expected_log_ret += (weight / 0.958) * math.log(curr_prices[pair] / self.REF_PRICES[pair])
        assert math.isclose(result["log_return"], expected_log_ret, rel_tol=1e-12)
        assert math.isclose(result["return"], math.expm1(expected_log_ret), rel_tol=1e-12)

    def test_negative_usd_strength_uniform_ratio(self):
        """All pairs move in USD-negative direction by same ratio."""
        ratio = 0.999  # 0.1% USD weakness
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = {
            "frxEURUSD": self.REF_PRICES["frxEURUSD"] / ratio,
            "frxUSDJPY": self.REF_PRICES["frxUSDJPY"] * ratio,
            "frxGBPUSD": self.REF_PRICES["frxGBPUSD"] / ratio,
            "frxUSDCAD": self.REF_PRICES["frxUSDCAD"] * ratio,
            "frxUSDCHF": self.REF_PRICES["frxUSDCHF"] * ratio,
        }
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)

        assert result is not None
        assert result["log_return"] < 0
        assert result["return"] < 0

    def test_flat_zero_return(self):
        """No price change -> zero return."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr = _base_snapshot(1001, self.REF_PRICES)

        result = usd_proxy_context(prev, curr)

        assert result is not None
        assert result["log_return"] == 0.0
        assert result["return"] == 0.0

    def test_each_pair_orientation(self):
        """Test each pair's contribution sign independently."""
        # Move only EURUSD down (USD positive) - weight is negative, so log(ratio) negative -> positive contribution
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxEURUSD"] = self.REF_PRICES["frxEURUSD"] * 0.999  # EURUSD down = USD up
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        assert result is not None
        assert result["log_return"] > 0  # USD strengthened

        # Move only USDJPY up (USD positive) - weight positive, log(ratio) positive -> positive contribution
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxUSDJPY"] = self.REF_PRICES["frxUSDJPY"] * 1.001
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        assert result is not None
        assert result["log_return"] > 0

        # Move only GBPUSD down (USD positive) - weight negative, log(ratio) negative -> positive contribution
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxGBPUSD"] = self.REF_PRICES["frxGBPUSD"] * 0.999
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        assert result is not None
        assert result["log_return"] > 0

        # Move only USDCAD up (USD positive) - weight positive, log(ratio) positive -> positive contribution
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxUSDCAD"] = self.REF_PRICES["frxUSDCAD"] * 1.001
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        assert result is not None
        assert result["log_return"] > 0

        # Move only USDCHF up (USD positive) - weight positive, log(ratio) positive -> positive contribution
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxUSDCHF"] = self.REF_PRICES["frxUSDCHF"] * 1.001
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        assert result is not None
        assert result["log_return"] > 0

    def test_missing_pair(self):
        """Missing any of the 5 pairs returns None."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        del curr_prices["frxEURUSD"]
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_zero_price(self):
        """Zero price returns None."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxEURUSD"] = 0.0
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_negative_price(self):
        """Negative price returns None."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxEURUSD"] = -1.0
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_bool_price(self):
        """Boolean price (True/False) returns None."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxEURUSD"] = True  # bool is subclass of int
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_nan_price(self):
        """NaN price returns None."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxEURUSD"] = float("nan")
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_inf_price(self):
        """Infinite price returns None."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxEURUSD"] = float("inf")
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_huge_int_price(self):
        """Huge integer price (overflow risk) handled gracefully."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxEURUSD"] = 10**300
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        # Should not crash, may return None if overflow
        assert result is None or math.isfinite(result["log_return"])

    def test_extreme_ratio_overflow(self):
        """Extreme price ratios that could overflow log/exp."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr_prices["frxEURUSD"] = 1e-300
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)
        # Should not crash
        assert result is None or math.isfinite(result["log_return"])

    def test_mixed_timestamps_previous(self):
        """Mixed epochs in previous snapshot returns None."""
        prices = self.REF_PRICES.copy()
        prev = _base_snapshot(1000, prices)
        prev["frxEURUSD"]["epoch"] = 1001  # Different epoch
        curr = _base_snapshot(1002, prices)

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_mixed_timestamps_current(self):
        """Mixed epochs in current snapshot returns None."""
        prices = self.REF_PRICES.copy()
        prev = _base_snapshot(1000, prices)
        curr = _base_snapshot(1001, prices)
        curr["frxEURUSD"]["epoch"] = 1002  # Different epoch

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_previous_epoch_ge_current(self):
        """Previous epoch >= current epoch returns None."""
        prev = _base_snapshot(1001, self.REF_PRICES)
        curr = _base_snapshot(1000, self.REF_PRICES)  # current < previous

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_previous_epoch_eq_current(self):
        """Previous epoch == current epoch returns None."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr = _base_snapshot(1000, self.REF_PRICES)

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_bool_epoch(self):
        """Boolean epoch returns None."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = self.REF_PRICES.copy()
        curr = _base_snapshot(True, curr_prices)  # bool epoch

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_float_epoch(self):
        prev = _base_snapshot(1000.25, self.REF_PRICES)
        curr = _base_snapshot(1001.5, self.REF_PRICES)
        result = usd_proxy_context(prev, curr)
        assert result is not None
        assert result["previous_epoch"] == 1000.25
        assert result["as_of_epoch"] == 1001.5

    @pytest.mark.parametrize("field", ["epoch", "close"])
    def test_unrepresentable_integer(self, field):
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr = _base_snapshot(1001, self.REF_PRICES)
        curr["frxEURUSD"][field] = 10**10000
        assert usd_proxy_context(prev, curr) is None

    def test_missing_epoch_key(self):
        """Missing epoch key returns None."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr = _base_snapshot(1001, self.REF_PRICES)
        del curr["frxEURUSD"]["epoch"]

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_missing_close_key(self):
        """Missing close key returns None."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr = _base_snapshot(1001, self.REF_PRICES)
        del curr["frxEURUSD"]["close"]

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_non_dict_input(self):
        """Non-dict input returns None."""
        result = usd_proxy_context("not a dict", _base_snapshot(1001, self.REF_PRICES))
        assert result is None

        result = usd_proxy_context(_base_snapshot(1000, self.REF_PRICES), "not a dict")
        assert result is None

    def test_non_dict_pair_entry(self):
        """Non-dict pair entry returns None."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr = _base_snapshot(1001, self.REF_PRICES)
        curr["frxEURUSD"] = "not a dict"

        result = usd_proxy_context(prev, curr)
        assert result is None

    def test_deterministic_input_unchanged(self):
        """Function is deterministic - same input yields same output."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = {
            "frxEURUSD": 1.0840,
            "frxUSDJPY": 149.60,
            "frxGBPUSD": 1.2640,
            "frxUSDCAD": 1.3560,
            "frxUSDCHF": 0.8960,
        }
        curr = _base_snapshot(1001, curr_prices)

        result1 = usd_proxy_context(prev, curr)
        result2 = usd_proxy_context(prev, curr)

        assert result1 is not None
        assert result2 is not None
        assert result1 == result2
        # Verify input dicts unchanged
        assert prev["frxEURUSD"]["epoch"] == 1000
        assert curr["frxEURUSD"]["epoch"] == 1001

    def test_label_is_proxy(self):
        """Label is exactly 'PROXY'."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = {
            "frxEURUSD": 1.0840,
            "frxUSDJPY": 149.60,
            "frxGBPUSD": 1.2640,
            "frxUSDCAD": 1.3560,
            "frxUSDCHF": 0.8960,
        }
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)

        assert result is not None
        assert result["label"] == "PROXY"

    def test_return_structure(self):
        """Return dict has all required keys with correct types."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        curr_prices = {
            "frxEURUSD": 1.0840,
            "frxUSDJPY": 149.60,
            "frxGBPUSD": 1.2640,
            "frxUSDCAD": 1.3560,
            "frxUSDCHF": 0.8960,
        }
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)

        assert result is not None
        assert isinstance(result["previous_epoch"], int)
        assert isinstance(result["as_of_epoch"], int)
        assert isinstance(result["label"], str)
        assert isinstance(result["log_return"], float)
        assert isinstance(result["return"], float)
        assert isinstance(result["available"], bool)
        assert result["available"] is True

    def test_independent_expected_arithmetic(self):
        """Verify arithmetic against independent calculation, not function constants."""
        prev = _base_snapshot(1000, self.REF_PRICES)
        # 0.5% moves in USD-positive direction
        curr_prices = {
            "frxEURUSD": 1.0850 * 0.995,
            "frxUSDJPY": 149.50 * 1.005,
            "frxGBPUSD": 1.2650 * 0.995,
            "frxUSDCAD": 1.3550 * 1.005,
            "frxUSDCHF": 0.8950 * 1.005,
        }
        curr = _base_snapshot(1001, curr_prices)

        result = usd_proxy_context(prev, curr)

        assert result is not None

        # Independent calculation using raw weights and prices
        weights = {
            "frxEURUSD": -0.576,
            "frxUSDJPY": 0.136,
            "frxGBPUSD": -0.119,
            "frxUSDCAD": 0.091,
            "frxUSDCHF": 0.036,
        }
        weight_sum_abs = 0.958

        expected_log_ret = 0.0
        for pair in weights:
            expected_log_ret += (weights[pair] / weight_sum_abs) * math.log(curr_prices[pair] / self.REF_PRICES[pair])

        expected_ret = math.expm1(expected_log_ret)

        assert math.isclose(result["log_return"], expected_log_ret, rel_tol=1e-12)
        assert math.isclose(result["return"], expected_ret, rel_tol=1e-12)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
