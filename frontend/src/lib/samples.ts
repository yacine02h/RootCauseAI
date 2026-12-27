export interface LogSample {
  id: string;
  label: string;
  hint: string;
  log: string;
}

export const SAMPLES: LogSample[] = [
  {
    id: "python-gateway",
    label: "Python · ConnectionError",
    hint: "payments-api cannot reach the gateway",
    log: `2026-12-26 03:14:22,881 ERROR [payments-api] Unhandled exception in request handler
Traceback (most recent call last):
  File "/srv/app/api/webhooks.py", line 88, in handle
    payload = charge_service.sync(order_id)
  File "/srv/app/services/charge.py", line 141, in sync
    return self.client.post(url, json=body).json()
  File "/srv/app/clients/gateway.py", line 63, in post
    raise ConnectionError(f"Connection refused: {host}:443")
ConnectionError: Connection refused: gateway.internal:443
`,
  },
  {
    id: "node-billing",
    label: "Node · TypeError",
    hint: "checkout crashes on a missing price object",
    log: `TypeError: Cannot read properties of undefined (reading 'amount')
    at computeBreakdown (/app/src/billing/breakdown.ts:42:18)
    at processTicksAndRejections (node:internal/process/task_queues:95:5)
    at async orderRoutes.post (/app/src/routes/orders.ts:118:22)
`,
  },
  {
    id: "java-pool",
    label: "Java · Pool timeout",
    hint: "orders-api exhausted the HikariCP pool",
    log: `java.lang.IllegalStateException: Failed to process order
	at com.acme.orders.OrderService.process(OrderService.java:212)
	at com.acme.orders.OrderController.submit(OrderController.java:74)
Caused by: java.sql.SQLTransientConnectionException: HikariPool-1 - Connection is not available, request timed out after 30000ms
	at com.zaxxer.hikari.pool.HikariPool.createTimeoutException(HikariPool.java:696)
	at com.zaxxer.hikari.pool.HikariPool.getConnection(HikariPool.java:201)
`,
  },
  {
    id: "go-session",
    label: "Go · nil panic",
    hint: "checkout-worker panics flushing a nil session",
    log: `panic: runtime error: invalid memory address or nil pointer dereference
[signal SIGSEGV: segmentation violation code=0x1 addr=0x0 pc=0x8f21a4]

goroutine 42 [running]:
main.(*Session).Flush(0xc0001a2000)
	/home/ci/app/internal/session/session.go:118 +0x2c
main.handleCheckout(0xc0001a2000)
	/home/ci/app/internal/http/checkout.go:57 +0x91
`,
  },
];
