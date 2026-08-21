#!/usr/bin/env python3
"""
Export finished-order history from a saved IBKR Flex statement.

The agent serves this from a file on disk, the same way it serves the
watchlist, so TWS does not need to be running and read-only mode is
irrelevant.

Setup (one time, in Client Portal):

    Performance & Reports > Flex Queries > Activity Flex
      - Trades section enabled
      - 'Level of Detail' set to Order
      - Format: CSV

Run the query, download the file, and save it where the agent looks
(settings.ini [flex] statement_path, default ~/Jts/trades.csv). Refresh that
file whenever you want newer history.

Fields are normalized to match the live execution feed from GetExecutions:
BUY/SELL sides, positive quantities, ISO 8601 timestamps.

Examples:
    # Whole statement to CSV
    python download_trade_history.py -o trades.csv

    # A single symbol
    python download_trade_history.py --symbol AAPL

    # Individual fills instead of orders, if the query was built that way
    python download_trade_history.py --level EXECUTION

    # A statement kept somewhere else
    python download_trade_history.py --statement-path ~/Downloads/flex.csv
"""

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "stubs"))

import grpc
import tws_pb2
import tws_pb2_grpc

COLUMNS = [
    "account",
    "ib_order_id",
    "trade_id",
    "executed_at",
    "order_time",
    "trade_date",
    "settle_date",
    "symbol",
    "con_id",
    "sec_type",
    "description",
    "isin",
    "listing_exchange",
    "exchange",
    "currency",
    "side",
    "quantity",
    "price",
    "gross_amount",
    "proceeds",
    "commission",
    "commission_currency",
    "taxes",
    "net_cash",
    "realized_pnl",
    "mtm_pnl",
    "fx_rate_to_base",
    "order_type",
    "open_close",
    "transaction_type",
    "notes",
    "level_of_detail",
    "underlying_symbol",
    "put_call",
    "strike",
    "expiry",
    "multiplier",
]


def summarize(rows):
    """Roll orders up by symbol and side, with commission and turnover totals."""
    by_symbol = {}
    by_side = {}
    commission = 0.0
    realized = 0.0

    for row in rows:
        by_symbol[row["symbol"]] = by_symbol.get(row["symbol"], 0) + 1
        by_side[row["side"]] = by_side.get(row["side"], 0) + 1
        commission += row["commission"]
        realized += row["realized_pnl"]

    return {
        "total_orders": len(rows),
        "by_side": by_side,
        "by_symbol": dict(sorted(by_symbol.items(), key=lambda kv: -kv[1])),
        "total_commission": round(commission, 2),
        "total_realized_pnl": round(realized, 2),
        "orders": rows,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Export finished-order history from a saved Flex statement"
    )
    parser.add_argument("--host", default="localhost", help="gRPC server host")
    parser.add_argument("--port", type=int, default=5005, help="gRPC server port")
    parser.add_argument(
        "--statement-path",
        default="",
        help="Override the configured statement path",
    )
    parser.add_argument(
        "--level",
        default="",
        help="levelOfDetail to keep (default ORDER; ALL keeps every row)",
    )
    parser.add_argument("--symbol", default="", help="Filter to one symbol")
    parser.add_argument(
        "--format",
        choices=["csv", "json", "summary"],
        default="csv",
        help="Output format",
    )
    parser.add_argument("-o", "--output", help="Output file (default: stdout)")

    args = parser.parse_args()

    channel = grpc.insecure_channel(f"{args.host}:{args.port}")
    stub = tws_pb2_grpc.TWSAgentStub(channel)

    try:
        response = stub.GetTradeHistory(
            tws_pb2.TradeHistoryRequest(
                statement_path=args.statement_path,
                level=args.level,
                symbol=args.symbol,
            )
        )
    except grpc.RpcError as e:
        print(f"Error: {e.details()}", file=sys.stderr)
        sys.exit(1)

    rows = [{column: getattr(o, column) for column in COLUMNS} for o in response.orders]

    print(
        f"{len(rows)} order(s) from {response.statement_path}"
        f" covering {response.from_date}..{response.to_date}",
        file=sys.stderr,
    )

    if args.format == "csv":
        handle = open(args.output, "w", newline="") if args.output else sys.stdout
        try:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        finally:
            if args.output:
                handle.close()
    else:
        payload = summarize(rows) if args.format == "summary" else rows
        text = json.dumps(payload, indent=2)
        if args.output:
            with open(args.output, "w") as f:
                f.write(text)
        else:
            print(text)

    if args.output:
        print(f"Wrote {len(rows)} order(s) to {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
