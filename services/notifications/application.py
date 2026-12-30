import time
from datetime import datetime
from services.notifications.domain import message


class Notifications:
    def __init__(self, store, channel):
        self.store = store
        self.channel = channel

    def handle(self, m):
        d = m["data"]
        oid = d["order_id"]
        with self.store.transaction() as tx:
            tx.lock(oid)
            if tx.seen(m["id"]):
                return
            if m["type"] == "OrderCancelled":
                tx.put("cancelled:" + oid, "cancelled", {"order_id": oid})
            if m["type"] in ("OrderConfirmed", "SendReminder") and tx.get(
                "cancelled:" + oid
            ):
                tx.remember(m["id"])
                return
            key = oid + ":" + m["type"]
            old = tx.get(key)
            if not old:
                body = message(m["type"], d)
                result = self.channel.send(key, body)
                tx.put(
                    key,
                    "notification",
                    {
                        "id": key,
                        "user_id": d["user_id"],
                        "created": time.time(),
                        **body,
                        **result,
                    },
                )
            if m["type"] == "OrderConfirmed":
                tx.put(
                    "reminder:" + oid,
                    "reminder",
                    {"order": d, "sent": False, "cancelled": False},
                )
            if m["type"] == "OrderCancelled":
                reminder = tx.get("reminder:" + oid)
                if reminder:
                    tx.put(
                        "reminder:" + oid, "reminder", {**reminder, "cancelled": True}
                    )
            tx.remember(m["id"])

    def tick(self):
        with self.store.transaction() as tx:
            rows = tx.all("reminder")
        for row in rows:
            d = row["order"]
            oid = d["order_id"]
            with self.store.transaction() as tx:
                tx.lock(oid)
                row = tx.get("reminder:" + oid)
                when = datetime.fromisoformat(
                    d["date"].replace("Z", "+00:00")
                ).timestamp()
                if (
                    not row["sent"]
                    and not row["cancelled"]
                    and 0 < when - time.time() < 86400
                ):
                    tx.emit("SendReminder", d)
                    tx.put("reminder:" + oid, "reminder", {**row, "sent": True})
