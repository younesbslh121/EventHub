import time, uuid
from services.orders.domain import replay, transition, CANCELLING, BeforeEventRefund
from services.orders.ports import EventUnitOfWork
from shared.telemetry import FLOWS, FLOW_TIME


class Orders:
    def __init__(self, store: EventUnitOfWork, refund_policy=None):
        self.store = store
        self.refund_policy = refund_policy or BeforeEventRefund()

    def save(self, tx, o, typ, patch):
        tx.append(o["order_id"], typ, patch, expected=o.get("version", 0))
        current = replay(tx.stream(o["order_id"]))
        tx.put(o["order_id"], "order", current)
        return current

    def create(self, u, event_id, quantity, ticket_type, key, mode):
        oid = str(uuid.uuid5(uuid.NAMESPACE_URL, u["sub"] + ":" + key))
        with self.store.transaction() as tx:
            tx.lock(oid)
            old = tx.get(oid)
            if old:
                if (
                    old["event_id"],
                    old["quantity"],
                    old["ticket_type"],
                    old["payment_mode"],
                ) != (event_id, quantity, ticket_type, mode):
                    raise ValueError("Clé déjà utilisée pour une autre demande")
                return old
            o = {
                "order_id": oid,
                "event_id": event_id,
                "quantity": quantity,
                "ticket_type": ticket_type,
                "user_id": u["sub"],
                "email": u["email"],
                "payment_mode": mode,
                "status": "RESERVING",
                "created": time.time(),
                "amount": 0,
            }
            o = self.save(tx, o, "OrderCreated", o)
            tx.emit("ReserveSeats", o)
            return o

    def cancel_in(self, tx, o, reason):
        if o["status"] in CANCELLING:
            return o
        o = self.save(
            tx, o, "CancellationRequested", {"status": "CANCELLING", "reason": reason}
        )
        tx.emit("RevokeTickets", o)
        return o

    def handle(self, m):
        d = m["data"]
        if m["type"] == "EventCancelled":
            # Event tombstone survives early delivery; it is checked again on SeatsHeld.
            with self.store.transaction() as tx:
                tx.lock("event:" + d["event_id"])
                tx.put("cancel:" + d["event_id"], "cancelled_event", d)
                ids = [
                    o["order_id"]
                    for o in tx.all("order")
                    if o["event_id"] == d["event_id"]
                ]
            for oid in ids:
                with self.store.transaction() as tx:
                    tx.lock(oid)
                    self.cancel_in(tx, tx.get(oid), d["reason"])
            with self.store.transaction() as tx:
                if not tx.seen(m["id"]):
                    tx.remember(m["id"])
            return
        oid = d["order_id"]
        with self.store.transaction() as tx:
            tx.lock(oid)
            if tx.seen(m["id"]):
                return
            o = tx.get(oid)
            if not o:
                raise ValueError("Unknown order")
            if tx.get("cancel:" + o["event_id"]) and o["status"] not in CANCELLING:
                self.cancel_in(tx, o, "Événement annulé")
                o = tx.get(oid)
            result = transition(o, m["type"], d)
            if result:
                patch, command = result
                o = self.save(tx, o, m["type"], patch)
                tx.emit(command, o)
                if command == "OrderConfirmed" or (
                    command == "OrderCancelled"
                    and not any(e["type"] == "TicketsIssued" for e in tx.stream(oid))
                ):
                    FLOWS.labels(
                        "booking",
                        "success" if command == "OrderConfirmed" else "cancelled",
                    ).inc()
                    FLOW_TIME.labels("booking").observe(time.time() - o["created"])
            tx.remember(m["id"])
