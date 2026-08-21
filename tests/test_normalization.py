"""
Tests for the normalization applied to both the live and historical feeds.

GetExecutions and GetTradeHistory are meant to be schema-compatible, but the
integration tests that would prove it skip whenever the account has no recent
activity. These exercise the shared helpers directly so the contract stays
covered regardless of account state.
"""

import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "app"))

from service import (  # noqa: E402
    _csv_float,
    _flex_date,
    _flex_datetime,
    _iso,
    _num,
    _side,
)


class TestSide:
    """IB spells direction BOT/SLD on fills and BUY/SELL on orders."""

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("BOT", "BUY"),
            ("SLD", "SELL"),
            ("BUY", "BUY"),
            ("SELL", "SELL"),
            ("bot", "BUY"),
            (" sld ", "SELL"),
        ],
    )
    def test_normalizes_to_buy_sell(self, raw, expected):
        assert _side(raw) == expected

    def test_unknown_value_passes_through(self):
        """Better to surface an odd value than to silently map it wrong."""
        assert _side("SSHORT") == "SSHORT"

    def test_empty(self):
        assert _side("") == ""


class TestNum:
    """IB reports absent numerics as type-max sentinels, not null."""

    def test_unset_double(self):
        assert _num(1.7976931348623157e308) == 0.0

    def test_unset_integer(self):
        assert _num(2**31 - 1) == 0.0

    def test_unset_decimal(self):
        assert _num(Decimal(2**127 - 1)) == 0.0

    def test_none(self):
        assert _num(None) == 0.0

    def test_real_values_survive(self):
        assert _num(Decimal("100")) == 100.0
        assert _num(190.25) == 190.25
        assert _num(0) == 0.0
        assert _num(-1.05) == -1.05


class TestIso:
    def test_ib_zoned_format(self):
        assert _iso("20260821 15:30:12 US/Eastern") == "2026-08-21T19:30:12+00:00"

    def test_ib_naive_format_is_treated_as_utc(self):
        assert _iso("20260821 15:30:12") == "2026-08-21T15:30:12+00:00"

    def test_date_only(self):
        assert _iso("20260821") == "2026-08-21T00:00:00+00:00"

    def test_empty(self):
        assert _iso("") == ""

    def test_unparseable_passes_through(self):
        """A pass-through beats raising inside a response mapping."""
        assert _iso("not a date") == "not a date"


class TestFlexDatetime:
    def test_semicolon_form_without_timezone_stays_naive(self):
        """IBKR omits the offset; inventing one shifts every row."""
        result = _flex_datetime("20260330;114829")

        assert result == "2026-03-30T11:48:29"
        assert "+" not in result

    def test_timezone_anchors_to_utc(self):
        assert (
            _flex_datetime("20260330;114829", "America/New_York")
            == "2026-03-30T15:48:29+00:00"
        )

    def test_winter_date_uses_standard_offset(self):
        """EST is UTC-5; EDT is UTC-4. The conversion must be DST-aware."""
        assert (
            _flex_datetime("20260115;114829", "America/New_York")
            == "2026-01-15T16:48:29+00:00"
        )

    def test_utc_timezone_is_a_no_op_shift(self):
        assert _flex_datetime("20260330;114829", "UTC") == "2026-03-30T11:48:29+00:00"

    def test_date_only(self):
        assert _flex_datetime("20260330") == "2026-03-30"

    def test_date_only_with_timezone(self):
        """A zone is meaningless without a time and must not leak into output."""
        assert _flex_datetime("20260330", "America/New_York") == "2026-03-30"

    def test_empty(self):
        assert _flex_datetime("") == ""
        assert _flex_datetime(None) == ""


class TestFlexDate:
    def test_yyyymmdd(self):
        assert _flex_date("20260330") == "2026-03-30"

    def test_already_iso_passes_through(self):
        assert _flex_date("2026-03-30") == "2026-03-30"

    def test_empty(self):
        assert _flex_date("") == ""
        assert _flex_date(None) == ""


class TestCsvFloat:
    def test_blank_is_zero(self):
        assert _csv_float("") == 0.0
        assert _csv_float(None) == 0.0

    def test_thousands_separator(self):
        assert _csv_float("1,725.50") == 1725.50

    def test_negative(self):
        assert _csv_float("-1.05") == -1.05

    def test_garbage_is_zero(self):
        assert _csv_float("n/a") == 0.0
