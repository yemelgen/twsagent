#!/usr/bin/env python3
"""
Download orders and trade fills from Interactive Brokers.

Open orders and executions are served while the TWS API is in read-only mode.
Completed orders are not: TWS rejects reqCompletedOrders with error 321 unless
'Read-Only API' is unchecked in Global Configuration > API > Settings.

Examples:
    # Currently working orders (including ones placed manually in TWS)
    python download_orders.py open

    # Today's fills
    python download_orders.py executions

    # Fills for the last 7 days (needs TWS 10.30+)
    python download_orders.py executions --last-n-days 7

    # Terminal-state orders (requires read-only mode to be off)
    python download_orders.py completed --api-only

    # Save to file
    python download_orders.py open -o orders.json
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "stubs"))

import grpc
import tws_pb2
import tws_pb2_grpc


def fetch_open_orders(stub, args):
    """Currently working orders"""
    request = tws_pb2.OpenOrdersRequest(client_only=args.client_only)
    response = stub.GetOpenOrders(request)

    return [
        {
            "order_id": o.order_id,
            "client_id": o.client_id,
            "perm_id": o.perm_id,
            "parent_id": o.parent_id,
            "con_id": o.con_id,
            "symbol": o.symbol,
            "sec_type": o.sec_type,
            "exchange": o.exchange,
            "currency": o.currency,
            "local_symbol": o.local_symbol,
            "trading_class": o.trading_class,
            "action": o.action,
            "total_quantity": o.total_quantity,
            "order_type": o.order_type,
            "lmt_price": o.lmt_price,
            "aux_price": o.aux_price,
            "trail_stop_price": o.trail_stop_price,
            "trailing_percent": o.trailing_percent,
            "status": o.status,
            "filled_quantity": o.filled_quantity,
            "remaining": o.remaining,
            "avg_fill_price": o.avg_fill_price,
            "last_fill_price": o.last_fill_price,
            "why_held": o.why_held,
            "tif": o.tif,
            "outside_rth": o.outside_rth,
            "order_ref": o.order_ref,
            "account": o.account,
        }
        for o in response.orders
    ]


def fetch_executions(stub, args):
    """Trade fills"""
    request = tws_pb2.ExecutionsRequest(
        client_id=args.client_id,
        account=args.account,
        time=args.time,
        symbol=args.symbol,
        sec_type=args.sec_type,
        exchange=args.exchange,
        side=args.side,
        last_n_days=args.last_n_days,
        specific_dates=args.date or [],
    )
    response = stub.GetExecutions(request)

    return [
        {
            "exec_id": e.exec_id,
            "executed_at": e.executed_at,
            "account": e.account,
            "con_id": e.con_id,
            "symbol": e.symbol,
            "sec_type": e.sec_type,
            "exchange": e.exchange,
            "currency": e.currency,
            "local_symbol": e.local_symbol,
            "trading_class": e.trading_class,
            "side": e.side,
            "quantity": e.quantity,
            "price": e.price,
            "cum_qty": e.cum_qty,
            "avg_price": e.avg_price,
            "order_id": e.order_id,
            "client_id": e.client_id,
            "perm_id": e.perm_id,
            "order_ref": e.order_ref,
            "model_code": e.model_code,
            "liquidation": e.liquidation,
            "last_liquidity": e.last_liquidity,
            "commission": e.commission,
            "commission_currency": e.commission_currency,
            "realized_pnl": e.realized_pnl,
        }
        for e in response.executions
    ]


def fetch_completed_orders(stub, args):
    """Terminal-state orders. Blocked while the API is in read-only mode.

    IB omits fill prices and commissions from this message, so those are left
    out here rather than reported as zero. Use 'executions' for realized
    prices and costs.
    """
    request = tws_pb2.CompletedOrdersRequest(api_only=args.api_only)
    response = stub.GetCompletedOrders(request)

    return [
        {
            "order_id": o.order_id,
            "client_id": o.client_id,
            "perm_id": o.perm_id,
            "con_id": o.con_id,
            "symbol": o.symbol,
            "sec_type": o.sec_type,
            "exchange": o.exchange,
            "currency": o.currency,
            "local_symbol": o.local_symbol,
            "action": o.action,
            "total_quantity": o.total_quantity,
            "filled_quantity": o.filled_quantity,
            "remaining": o.remaining,
            "order_type": o.order_type,
            "lmt_price": o.lmt_price,
            "aux_price": o.aux_price,
            "status": o.status,
            "completed_time": o.completed_time,
            "completed_status": o.completed_status,
            "tif": o.tif,
            "outside_rth": o.outside_rth,
            "parent_perm_id": o.parent_perm_id,
            "order_ref": o.order_ref,
        }
        for o in response.orders
    ]


FETCHERS = {
    "open": fetch_open_orders,
    "executions": fetch_executions,
    "completed": fetch_completed_orders,
}


def summarize(records, kind):
    """Roll records up by status/symbol with commission and quantity totals"""
    by_status = {}
    by_symbol = {}
    total_commission = 0.0
    total_quantity = 0.0

    for record in records:
        status = record.get("status") or record.get("side", "")
        symbol = record["symbol"]

        by_status[status] = by_status.get(status, 0) + 1
        by_symbol[symbol] = by_symbol.get(symbol, 0) + 1
        total_commission += record.get("commission", 0.0)
        total_quantity += record.get("quantity", 0.0)

    summary = {
        "kind": kind,
        "total": len(records),
        "by_status": by_status,
        "by_symbol": by_symbol,
        "total_commission": round(total_commission, 2),
        "records": records,
    }
    if kind == "executions":
        summary["total_quantity"] = total_quantity
    return summary


def main():
    parser = argparse.ArgumentParser(
        description="Download orders and trade fills from IB"
    )
    parser.add_argument(
        "kind",
        nargs="?",
        default="open",
        choices=sorted(FETCHERS),
        help="What to download (default: open)",
    )
    parser.add_argument("--host", default="localhost", help="gRPC server host")
    parser.add_argument("--port", type=int, default=5005, help="gRPC server port")
    parser.add_argument(
        "--format",
        choices=["json", "flat", "summary"],
        default="json",
        help="Output format (json=pretty, flat=one per line, summary=stats)",
    )
    parser.add_argument("-o", "--output", help="Output file (default: stdout)")

    open_group = parser.add_argument_group("open orders")
    open_group.add_argument(
        "--client-only",
        action="store_true",
        help="Only orders placed by this client id",
    )

    exec_group = parser.add_argument_group("executions")
    exec_group.add_argument(
        "--client-id", type=int, default=0, help="Filter by client id (0=all)"
    )
    exec_group.add_argument("--account", default="", help="Filter by account")
    exec_group.add_argument(
        "--time",
        default="",
        help="Earliest fill, yyyymmdd-hh:mm:ss (UTC; the time is mandatory)",
    )
    exec_group.add_argument("--symbol", default="", help="Filter by symbol")
    exec_group.add_argument("--sec-type", default="", help="Filter by security type")
    exec_group.add_argument("--exchange", default="", help="Filter by exchange")
    exec_group.add_argument(
        "--side", default="", choices=["", "BUY", "SELL"], help="Filter by side"
    )
    exec_group.add_argument(
        "--last-n-days", type=int, default=0, help="Lookback in days (TWS 10.30+)"
    )
    exec_group.add_argument(
        "--date",
        action="append",
        help="Specific date YYYYMMDD, repeatable (TWS 10.30+)",
    )

    completed_group = parser.add_argument_group("completed orders")
    completed_group.add_argument(
        "--api-only",
        action="store_true",
        help="Only return orders placed via API",
    )

    args = parser.parse_args()

    channel = grpc.insecure_channel(f"{args.host}:{args.port}")
    stub = tws_pb2_grpc.TWSAgentStub(channel)

    try:
        records = FETCHERS[args.kind](stub, args)
    except grpc.RpcError as e:
        print(f"Error: {e.details()}", file=sys.stderr)
        if "Read-Only" in (e.details() or ""):
            print(
                "\nTWS rejected this request because the API is in read-only "
                "mode.\nUse 'open' or 'executions' instead, or uncheck "
                "'Read-Only API' in\nGlobal Configuration > API > Settings.",
                file=sys.stderr,
            )
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if args.format == "flat":
        output = "\n".join(json.dumps(record) for record in records)
    elif args.format == "summary":
        output = json.dumps(summarize(records, args.kind), indent=2)
    else:
        output = json.dumps(records, indent=2)

    if args.output:
        with open(args.output, "w") as f:
            f.write(output)
        print(f"Wrote {len(records)} {args.kind} record(s) to {args.output}")
    else:
        print(output)
        print(f"\nDownloaded {len(records)} {args.kind} record(s)", file=sys.stderr)


if __name__ == "__main__":
    main()
