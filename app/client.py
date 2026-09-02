#!/usr/bin/env python
"""Definitions for the IB API client and utility classes."""

from __future__ import annotations

import logging
import threading
from decimal import Decimal
from typing import Any

from ibapi.client import EClient
from ibapi.commission_and_fees_report import CommissionAndFeesReport
from ibapi.common import BarData, TickAttrib
from ibapi.const import NO_VALID_ID
from ibapi.contract import Contract, ContractDescription, ContractDetails
from ibapi.errors import NOT_CONNECTED
from ibapi.execution import Execution
from ibapi.order import Order
from ibapi.order_state import OrderState
from ibapi.ticktype import TickType
from ibapi.wrapper import EWrapper

logger = logging.getLogger("IBClient")


class IBClient(EWrapper, EClient):
    """Custom IB API client extending EClient and EWrapper.

    Do not add business logic here, only IB API callbacks.
    Callbacks can corrupt data when doing more than
    just storing values.
    """

    def __init__(self) -> None:
        EWrapper.__init__(self)
        EClient.__init__(self, self)
        self.events: dict[int | str, threading.Event] = {}
        self.data: dict[int | str, Any] = {}
        self.next_valid_id: int = 1
        self.id_lock = threading.Lock()
        self.data_lock = threading.Lock()
        self.connection_ready = threading.Event()

    def nextValidId(self, orderId: int) -> None:
        """Receives the next valid order ID from IB API.
        This is called automatically upon connection.
        """

        with self.id_lock:
            self.next_valid_id = orderId
            logger.info(f"Next valid ID received from IB: {orderId}")
        # Signal that connection is ready
        self.connection_ready.set()

    def start_request(self) -> int:
        """Starts a new request using IB-provided valid IDs."""

        with self.id_lock:
            req_id = self.next_valid_id
            self.next_valid_id += 1
        self.events[req_id] = threading.Event()
        return req_id

    def _bucket(self, req_id: int | str) -> list:
        """Returns the list accumulator for a request, resetting stale values.

        Must be called while holding data_lock.
        """

        value = self.data.get(req_id)
        if not isinstance(value, list):
            value = []
            self.data[req_id] = value
        return value

    def end_request(self, req_id: int) -> None:
        """Ends a request."""

        if req_id in self.events:
            self.events[req_id].clear()
            del self.events[req_id]
        with self.data_lock:
            if req_id in self.data:
                del self.data[req_id]

    def contractDetails(self, reqId: int, details: ContractDetails) -> None:
        """Handles contract details responses."""

        if reqId not in self.events:
            return
        with self.data_lock:
            self._bucket(reqId).append(details)

    def contractDetailsEnd(self, reqId: int) -> None:
        """Handles the end of contract details responses."""

        if reqId in self.events:
            self.events[reqId].set()

    def historicalData(self, reqId: int, bar: BarData) -> None:
        """Handles historical data responses."""

        if reqId not in self.events:
            return
        with self.data_lock:
            self._bucket(reqId).append(bar)

    def historicalDataEnd(self, reqId: int, start: str, end: str) -> None:
        """Handles the end of historical data responses."""

        if reqId in self.events:
            self.events[reqId].set()

    def historicalTicks(self, reqId: int, ticks: list, done: bool) -> None:
        """Handles historical tick responses for MIDPOINT data."""

        with self.data_lock:
            self._bucket(reqId).extend(ticks)
        if done and reqId in self.events:
            self.events[reqId].set()

    def historicalTicksBidAsk(self, reqId: int, ticks: list, done: bool) -> None:
        """Handles historical tick responses for BID_ASK data."""

        with self.data_lock:
            self._bucket(reqId).extend(ticks)
        if done and reqId in self.events:
            self.events[reqId].set()

    def historicalTicksLast(self, reqId: int, ticks: list, done: bool) -> None:
        """Handles historical tick responses for TRADES data."""

        with self.data_lock:
            self._bucket(reqId).extend(ticks)
        if done and reqId in self.events:
            self.events[reqId].set()

    def securityDefinitionOptionParameter(
        self,
        reqId: int,
        exchange: str,
        underlyingConId: int,
        tradingClass: str,
        multiplier: str,
        expirations: set[str],
        strikes: set[float],
    ) -> None:
        """Handles security definition option parameter responses."""

        if reqId not in self.events:
            return
        with self.data_lock:
            self._bucket(reqId).append(
                {
                    "under_con_id": underlyingConId,
                    "exchange": exchange,
                    "trading_class": tradingClass,
                    "multiplier": multiplier,
                    "expirations": expirations,
                    "strikes": strikes,
                }
            )

    def securityDefinitionOptionParameterEnd(self, reqId: int) -> None:
        """Handles the end of security definition option parameter responses."""

        if reqId in self.events:
            self.events[reqId].set()

    def symbolSamples(
        self, reqId: int, contractDescriptions: list[ContractDescription]
    ) -> None:
        """Handles symbol samples responses."""

        if reqId in self.events:
            with self.data_lock:
                self.data[reqId] = contractDescriptions
            self.events[reqId].set()

    def tickPrice(
        self, reqId: int, tickType: TickType, price: float, attrib: TickAttrib
    ) -> None:
        """Handles real-time market data responses."""

        if reqId in self.events:
            with self.data_lock:
                self.data[reqId] = price
            self.events[reqId].set()

    def wshMetaData(self, reqId: int, dataJson: str) -> None:
        """Handles WSH metadata responses (available event types)."""

        if reqId in self.events:
            with self.data_lock:
                self.data[reqId] = dataJson
            self.events[reqId].set()

    def wshEventData(self, reqId: int, dataJson: str) -> None:
        """Handles WSH event data responses (corporate events)."""

        if reqId in self.events:
            with self.data_lock:
                self.data[reqId] = dataJson
            self.events[reqId].set()

    def position(
        self, account: str, contract: Contract, position: float, avgCost: float
    ) -> None:
        """Handles position responses."""
        with self.data_lock:
            self._bucket("positions").append(
                {
                    "account": account,
                    "contract": contract,
                    "position": float(position),
                    "avgCost": avgCost,
                }
            )

    def positionEnd(self) -> None:
        """Handles the end of position responses."""

        if "positions" in self.events:
            self.events["positions"].set()

    def openOrder(
        self, orderId: int, contract: Contract, order: Order, orderState: OrderState
    ) -> None:
        """Handles open order responses."""

        if "open_orders" not in self.events:
            return
        with self.data_lock:
            self._bucket("open_orders").append(
                {
                    "contract": contract,
                    "order": order,
                    "order_state": orderState,
                }
            )

    def orderStatus(
        self,
        orderId: int,
        status: str,
        filled: Decimal,
        remaining: Decimal,
        avgFillPrice: float,
        permId: int,
        parentId: int,
        lastFillPrice: float,
        clientId: int,
        whyHeld: str,
        mktCapPrice: float,
    ) -> None:
        """Handles order status updates.

        These carry the live fill state that openOrder omits. They also fire
        unsolicited, so they are only collected while a caller has staged the
        accumulator.
        """

        with self.data_lock:
            statuses = self.data.get("order_statuses")
            if not isinstance(statuses, dict):
                return
            statuses[permId] = {
                "status": status,
                "filled": filled,
                "remaining": remaining,
                "avg_fill_price": avgFillPrice,
                "last_fill_price": lastFillPrice,
                "why_held": whyHeld,
            }

    def openOrderEnd(self) -> None:
        """Handles the end of open order responses."""

        if "open_orders" in self.events:
            self.events["open_orders"].set()

    def execDetails(self, reqId: int, contract: Contract, execution: Execution) -> None:
        """Handles execution (trade fill) responses."""

        if reqId not in self.events:
            return
        with self.data_lock:
            self._bucket(reqId).append(
                {
                    "contract": contract,
                    "execution": execution,
                }
            )

    def execDetailsEnd(self, reqId: int) -> None:
        """Handles the end of execution responses."""

        if reqId in self.events:
            self.events[reqId].set()

    def commissionAndFeesReport(
        self, commissionAndFeesReport: CommissionAndFeesReport
    ) -> None:
        """Handles commission reports.

        These arrive without a request id and can trail execDetailsEnd, so
        they are collected into a standing map keyed by execution id.
        """

        with self.data_lock:
            commissions = self.data.get("commissions")
            if not isinstance(commissions, dict):
                return
            commissions[commissionAndFeesReport.execId] = commissionAndFeesReport

    def completedOrder(
        self, contract: Contract, order: Order, orderState: OrderState
    ) -> None:
        """Handles completed order responses."""

        with self.data_lock:
            self._bucket("completed_orders").append(
                {
                    "contract": contract,
                    "order": order,
                    "order_state": orderState,
                }
            )

    def completedOrdersEnd(self) -> None:
        """Handles the end of completed orders responses."""

        if "completed_orders" in self.events:
            self.events["completed_orders"].set()

    def scannerParameters(self, xml: str) -> None:
        """Handles scanner parameters response."""

        with self.data_lock:
            self.data["scanner_parameters"] = xml
        if "scanner_parameters" in self.events:
            self.events["scanner_parameters"].set()

    def scannerData(
        self,
        reqId: int,
        rank: int,
        contractDetails: ContractDetails,
        distance: str,
        benchmark: str,
        projection: str,
        legsStr: str,
    ) -> None:
        """Handles scanner data responses."""

        with self.data_lock:
            self._bucket(reqId).append(
                {
                    "rank": rank,
                    "contract_details": contractDetails,
                    "distance": distance,
                    "benchmark": benchmark,
                    "projection": projection,
                    "legs_str": legsStr,
                }
            )

    def scannerDataEnd(self, reqId: int) -> None:
        """Handles the end of scanner data responses."""

        if reqId in self.events:
            self.events[reqId].set()

    def error(
        self,
        reqId: int,
        errorTime: int,
        errorCode: int,
        errorString: str,
        advancedOrderRejectJson: str = "",
    ) -> None:
        """Handles errors."""

        # Codes 2100-2199 are informational: TWS keeps serving the request,
        # so they must not complete it or overwrite accumulated data.
        if 2100 <= errorCode < 2200:
            logger.warning(f"{reqId}: [{errorCode}] {errorString}")
            return

        logger.error(f"{reqId}: [{errorCode}] {errorString}")
        if reqId in self.events:
            with self.data_lock:
                self.data[reqId] = {"code": errorCode, "error": errorString}
            self.events[reqId].set()  # Ensure we don't block forever
            return

        if reqId == NO_VALID_ID:
            # Rejections such as read-only mode arrive with no request id, so
            # keyed requests would otherwise block until their timeout and
            # report that instead of the real cause.
            self._fail_keyed_requests(errorCode, errorString)

    def connectionClosed(self) -> None:
        """Handles TWS dropping the API socket.

        Requests already sent will never be answered, so they are failed here.
        Left alone they block until their own timeouts, which reports a rate
        limit that never happened and charges the pacer a backoff for it.
        """

        logger.error("TWS closed the API connection")
        self.connection_ready.clear()
        self._fail_requests(list(self.events), NOT_CONNECTED.code(), NOT_CONNECTED.msg())

    def _fail_keyed_requests(self, errorCode: int, errorString: str) -> None:
        """Completes every string-keyed request in flight with an error."""

        self._fail_requests(
            [key for key in self.events if isinstance(key, str)], errorCode, errorString
        )

    def _fail_requests(
        self, keys: list[int | str], errorCode: int, errorString: str
    ) -> None:
        """Completes the named requests with an error."""

        for key in keys:
            with self.data_lock:
                self.data[key] = {"code": errorCode, "error": errorString}
            event = self.events.get(key)
            if event is not None:
                event.set()
