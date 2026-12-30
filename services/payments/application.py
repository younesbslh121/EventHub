import time
from services.payments.domain import validate_charge
from services.payments.ports import PaymentProvider
from shared.telemetry import FLOWS, FLOW_TIME


class Payments:
    def __init__(self, store, provider: PaymentProvider):
        self.store = store
        self.provider = provider

    def handle(self, m):
        d = m["data"]
        oid = d["order_id"]
        with self.store.transaction() as tx:
            tx.lock(oid)
            if tx.seen(m["id"]):
                return
            started = time.monotonic()
            old = tx.get(oid)
            if m["type"] == "ChargePayment":
                if old and old["status"] == "refunded":
                    result = old
                else:
                    result = self.provider.charge(validate_charge(d))
                typ = (
                    "PaymentSucceeded"
                    if result["status"] == "paid"
                    else "PaymentFailed"
                )
                tx.put(
                    oid,
                    "payment",
                    {
                        **result,
                        "order_id": oid,
                        "user_id": d["user_id"],
                        "amount": d["amount"],
                    },
                )
                tx.emit(typ, {**d, "reason": result["status"]})
                FLOWS.labels(
                    "payment", "success" if typ == "PaymentSucceeded" else "failure"
                ).inc()
                FLOW_TIME.labels("payment").observe(time.monotonic() - started)
            else:
                result = self.provider.refund(oid)
                tx.put(
                    oid,
                    "payment",
                    {
                        **result,
                        "order_id": oid,
                        "user_id": d["user_id"],
                        "amount": d.get("amount", 0),
                    },
                )
                tx.emit("PaymentRefunded", d)
            tx.remember(m["id"])
