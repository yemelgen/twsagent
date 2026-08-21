"""
Tests for finished-order history served from a saved Flex statement.

These exercise the parser directly against fixture files, so they need neither
TWS nor a running gRPC server.
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "app"))

from service import IBServicer  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
STATEMENT = FIXTURES / "flex_trades.csv"


@pytest.fixture
def parser():
    return IBServicer(None, None)


def parse(parser, **kwargs):
    rows, coverage = parser._parse_flex_statement(str(STATEMENT), **kwargs)
    return rows, coverage


def test_parses_order_rows(parser):
    rows, coverage = parse(parser)

    assert len(rows) == 3
    assert coverage["from_date"] == "2026-03-30"
    assert coverage["to_date"] == "2026-04-09"


def test_side_is_normalized(parser):
    """Flex says BUY/SELL; live executions say BOT/SLD. Both must agree."""
    rows, _ = parse(parser)

    assert {r["side"] for r in rows} <= {"BUY", "SELL"}


def test_quantity_is_positive_magnitude(parser):
    """IBKR signs Quantity by direction; side carries it instead."""
    rows, _ = parse(parser)

    assert all(r["quantity"] > 0 for r in rows)
    sell = next(r for r in rows if r["side"] == "SELL")
    assert sell["quantity"] == 50.0


def test_numeric_fields_are_typed(parser):
    rows, _ = parse(parser)
    row = rows[0]

    assert isinstance(row["price"], float)
    assert isinstance(row["commission"], float)
    assert isinstance(row["con_id"], int)
    assert row["con_id"] == 139673266


def test_blank_numeric_cells_become_zero(parser):
    """Flex leaves Strike and Taxes empty for equities."""
    rows, _ = parse(parser)
    row = rows[0]

    assert row["strike"] == 0.0
    assert row["taxes"] == 0.0


def test_timestamps_are_naive_without_a_configured_timezone(parser):
    """IBKR omits the offset, so we must not invent one."""
    rows, _ = parse(parser)

    executed_at = rows[0]["executed_at"]
    assert executed_at == "2026-03-30T11:48:29"
    assert "+" not in executed_at


def test_timezone_anchors_timestamps_to_utc(parser):
    rows, _ = parse(parser, timezone_name="America/New_York")

    # 11:48:29 EDT is 15:48:29 UTC.
    assert rows[0]["executed_at"] == "2026-03-30T15:48:29+00:00"


def test_order_time_differs_from_execution_time(parser):
    """A resting order fills later than it was submitted."""
    rows, _ = parse(parser)
    row = next(r for r in rows if r["symbol"] == "LEVI")

    assert row["order_time"] == "2026-04-08T08:17:49"
    assert row["executed_at"] == "2026-04-08T09:31:27"


def test_symbol_filter(parser):
    rows, _ = parse(parser, symbol="AAL")

    assert len(rows) == 1
    assert rows[0]["symbol"] == "AAL"


def test_level_filter_rejects_a_mismatched_statement(parser):
    with pytest.raises(ValueError, match="No rows at level"):
        parse(parser, level="EXECUTION")


def test_level_all_keeps_every_row(parser):
    rows, _ = parse(parser, level="ALL")

    assert len(rows) == 3


def test_missing_file_is_reported_clearly(parser):
    with pytest.raises(FileNotFoundError, match="Flex statement not found"):
        parser._parse_flex_statement(str(FIXTURES / "does_not_exist.csv"))


def test_non_flex_csv_is_rejected(parser, tmp_path):
    wrong = tmp_path / "wrong.csv"
    wrong.write_text("Symbol,Quantity\nAAPL,100\n")

    with pytest.raises(ValueError, match="LevelOfDetail"):
        parser._parse_flex_statement(str(wrong))


def test_statement_with_no_trades(parser, tmp_path):
    """An empty period is valid, not an error."""
    empty = tmp_path / "empty.csv"
    header = (STATEMENT.read_text().splitlines())[0]
    empty.write_text(header + "\n")

    rows, coverage = parser._parse_flex_statement(str(empty))

    assert rows == []
    assert coverage == {"from_date": "", "to_date": ""}


def test_default_path_comes_from_settings():
    from settings import FLEX_STATEMENT_PATH

    assert FLEX_STATEMENT_PATH
    assert os.path.isabs(FLEX_STATEMENT_PATH)
