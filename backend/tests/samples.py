"""Realistic incident payloads used by the parser tests and the local demo."""

from __future__ import annotations

PYTHON_GATEWAY_REFUSED = """2026-12-26 03:14:22,881 ERROR [payments-api] Unhandled exception in request handler
Traceback (most recent call last):
  File "/srv/app/api/webhooks.py", line 88, in handle
    payload = charge_service.sync(order_id)
  File "/srv/app/services/charge.py", line 141, in sync
    return self.client.post(url, json=body).json()
  File "/srv/app/clients/gateway.py", line 63, in post
    raise ConnectionError(f"Connection refused: {host}:443")
ConnectionError: Connection refused: gateway.internal:443
"""

NODE_BILLING_UNDEFINED = """TypeError: Cannot read properties of undefined (reading 'amount')
    at computeBreakdown (/app/src/billing/breakdown.ts:42:18)
    at processTicksAndRejections (node:internal/process/task_queues:95:5)
    at async orderRoutes.post (/app/src/routes/orders.ts:118:22)
"""

JAVA_POOL_TIMEOUT = """java.lang.IllegalStateException: Failed to process order
\tat com.acme.orders.OrderService.process(OrderService.java:212)
\tat com.acme.orders.OrderController.submit(OrderController.java:74)
Caused by: java.sql.SQLTransientConnectionException: HikariPool-1 - Connection is not available, request timed out after 30000ms
\tat com.zaxxer.hikari.pool.HikariPool.createTimeoutException(HikariPool.java:696)
\tat com.zaxxer.hikari.pool.HikariPool.getConnection(HikariPool.java:201)
"""

GO_NIL_SESSION = """panic: runtime error: invalid memory address or nil pointer dereference
[signal SIGSEGV: segmentation violation code=0x1 addr=0x0 pc=0x8f21a4]

goroutine 42 [running]:
main.(*Session).Flush(0xc0001a2000)
\t/home/ci/app/internal/session/session.go:118 +0x2c
main.handleCheckout(0xc0001a2000)
\t/home/ci/app/internal/http/checkout.go:57 +0x91
"""

SAMPLE_LOGS: dict[str, str] = {
    "python": PYTHON_GATEWAY_REFUSED,
    "node": NODE_BILLING_UNDEFINED,
    "java": JAVA_POOL_TIMEOUT,
    "go": GO_NIL_SESSION,
}
