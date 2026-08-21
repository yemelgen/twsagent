"""
Tests for order and execution functionality.

GetCompletedOrders is rejected by TWS with error 321 while the API is in
read-only mode; those tests skip on INTERNAL. GetOpenOrders and GetExecutions
are served in read-only mode and are expected to succeed.
"""

import grpc
import pytest
import tws_pb2


@pytest.fixture
def connect(grpc_stub):
    """Ensure connection before running tests"""

    request = tws_pb2.ConnectRequest()
    response = grpc_stub.Connect(request)
    assert response.success, f"Connection failed: {response.message}"
    yield


def test_get_open_orders(grpc_stub, connect):
    """Test retrieving all open orders, including ones placed in TWS"""

    request = tws_pb2.OpenOrdersRequest(client_only=False)
    response = grpc_stub.GetOpenOrders(request)

    assert hasattr(response, "orders")
    assert len(response.orders) >= 0


def test_get_open_orders_client_only(grpc_stub, connect):
    """Test retrieving only orders placed by this client id"""

    all_orders = grpc_stub.GetOpenOrders(tws_pb2.OpenOrdersRequest())
    client_orders = grpc_stub.GetOpenOrders(tws_pb2.OpenOrdersRequest(client_only=True))

    # This client places no orders, so its subset cannot exceed the full set.
    assert len(client_orders.orders) <= len(all_orders.orders)


def test_open_orders_structure(grpc_stub, connect):
    """Test that open orders have expected fields and valid types"""

    response = grpc_stub.GetOpenOrders(tws_pb2.OpenOrdersRequest())

    if len(response.orders) == 0:
        pytest.skip("No open orders on the account")

    order = response.orders[0]

    assert isinstance(order.order_id, int)
    assert isinstance(order.perm_id, int)
    assert isinstance(order.con_id, int)
    assert isinstance(order.symbol, str)
    assert isinstance(order.order_type, str)
    assert isinstance(order.outside_rth, bool)

    assert order.action in ["BUY", "SELL", "SSHORT"]
    assert order.status != ""

    # Unset IB sentinels must be normalized rather than leaked as type maxima.
    assert order.total_quantity < 1e18
    assert order.lmt_price < 1e18
    assert order.aux_price < 1e18


def test_get_executions(grpc_stub, connect):
    """Test retrieving execution reports"""

    response = grpc_stub.GetExecutions(tws_pb2.ExecutionsRequest())

    assert hasattr(response, "executions")
    assert len(response.executions) >= 0


def test_executions_filter_by_symbol(grpc_stub, connect):
    """Test that the symbol filter is applied by TWS"""

    response = grpc_stub.GetExecutions(tws_pb2.ExecutionsRequest())
    if len(response.executions) == 0:
        pytest.skip("No executions in the TWS window")

    symbol = response.executions[0].symbol
    filtered = grpc_stub.GetExecutions(tws_pb2.ExecutionsRequest(symbol=symbol))

    assert len(filtered.executions) > 0
    assert all(e.symbol == symbol for e in filtered.executions)


def test_executions_structure(grpc_stub, connect):
    """Test that executions have expected fields and valid types"""

    response = grpc_stub.GetExecutions(tws_pb2.ExecutionsRequest())

    if len(response.executions) == 0:
        pytest.skip("No executions in the TWS window")

    execution = response.executions[0]

    assert execution.exec_id != ""
    assert execution.time != ""
    assert isinstance(execution.con_id, int)
    assert isinstance(execution.perm_id, int)
    assert isinstance(execution.symbol, str)

    # IB reports fill side as BOT/SLD; the service normalizes it so live and
    # historical rows share one vocabulary.
    assert execution.side in ["BUY", "SELL"]
    assert execution.quantity > 0
    assert execution.price > 0
    assert execution.quantity < 1e18
    # Timestamps are normalized to ISO 8601 to match TradeOrder.
    assert "T" in execution.executed_at


def test_get_completed_orders(grpc_stub, connect):
    """Test retrieving all completed orders"""

    request = tws_pb2.CompletedOrdersRequest(api_only=False)
    try:
        response = grpc_stub.GetCompletedOrders(request)
    except grpc.RpcError as e:
        if e.code() == grpc.StatusCode.INTERNAL:
            pytest.skip(f"IB API error: {e.details()}")
        raise

    # Response should be a list (may be empty for new accounts)
    assert hasattr(response, "orders")
    assert isinstance(len(response.orders), int)
    assert len(response.orders) >= 0


def test_get_completed_orders_api_only(grpc_stub, connect):
    """Test retrieving only API orders"""

    request = tws_pb2.CompletedOrdersRequest(api_only=True)
    try:
        response = grpc_stub.GetCompletedOrders(request)
    except grpc.RpcError as e:
        if e.code() == grpc.StatusCode.INTERNAL:
            pytest.skip(f"IB API error: {e.details()}")
        raise

    assert hasattr(response, "orders")
    assert isinstance(len(response.orders), int)
    assert len(response.orders) >= 0


def test_completed_orders_structure(grpc_stub, connect):
    """Test that orders have expected structure"""

    request = tws_pb2.CompletedOrdersRequest(api_only=False)
    try:
        response = grpc_stub.GetCompletedOrders(request)
    except grpc.RpcError as e:
        if e.code() == grpc.StatusCode.INTERNAL:
            pytest.skip(f"IB API error: {e.details()}")
        raise

    if len(response.orders) > 0:
        order = response.orders[0]

        # Check order ID fields
        assert hasattr(order, "order_id")
        assert hasattr(order, "client_id")
        assert hasattr(order, "perm_id")

        # Check contract fields
        assert hasattr(order, "con_id")
        assert hasattr(order, "symbol")
        assert hasattr(order, "sec_type")
        assert hasattr(order, "exchange")
        assert hasattr(order, "currency")

        # Check order details
        assert hasattr(order, "action")
        assert hasattr(order, "total_quantity")
        assert hasattr(order, "filled_quantity")
        assert hasattr(order, "order_type")

        # Check status
        assert hasattr(order, "status")
        assert hasattr(order, "completed_time")


def test_completed_orders_fields(grpc_stub, connect):
    """Test that order fields are accessible and have valid types"""

    request = tws_pb2.CompletedOrdersRequest(api_only=False)
    try:
        response = grpc_stub.GetCompletedOrders(request)
    except grpc.RpcError as e:
        if e.code() == grpc.StatusCode.INTERNAL:
            pytest.skip(f"IB API error: {e.details()}")
        raise

    if len(response.orders) > 0:
        order = response.orders[0]

        # Order IDs should be integers
        assert isinstance(order.order_id, int)
        assert isinstance(order.client_id, int)
        assert isinstance(order.perm_id, int)

        # Contract ID should be integer
        assert isinstance(order.con_id, int)

        # Strings should be strings
        assert isinstance(order.symbol, str)
        assert isinstance(order.action, str)
        assert isinstance(order.order_type, str)
        assert isinstance(order.status, str)

        # Quantities should be numeric
        assert isinstance(order.total_quantity, (int, float))
        assert isinstance(order.filled_quantity, (int, float))

        # Prices should be numeric
        assert isinstance(order.lmt_price, (int, float))
        assert isinstance(order.aux_price, (int, float))
        assert isinstance(order.avg_fill_price, (int, float))

        # Commission should be numeric
        assert isinstance(order.commission, (int, float))

        # Booleans should be boolean
        assert isinstance(order.outside_rth, bool)

        # Action should be BUY or SELL (or SSHORT for short sales)
        assert order.action in ["BUY", "SELL", "SSHORT"]
