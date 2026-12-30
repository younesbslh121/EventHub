from services.provider.domain import charge_result


class Provider:
    def __init__(self, store):
        self.store = store

    def charge(self, d):
        with self.store.transaction() as tx:
            tx.lock(d["key"])
            old = tx.get(d["key"])
            if old:
                return old, False
            row = {
                "key": d["key"],
                "status": charge_result(d["mode"]),
                "amount": d["amount"],
                "charges": 1 if d["mode"] != "decline" else 0,
                "refunds": 0,
            }
            tx.put(d["key"], "charge", row)
            return row, True

    def refund(self, key):
        with self.store.transaction() as tx:
            tx.lock(key)
            old = tx.get(key) or {"key": key, "charges": 0, "amount": 0, "refunds": 0}
            if old.get("status") == "refunded":
                return old
            row = {**old, "status": "refunded", "refunds": 1 if old["charges"] else 0}
            tx.put(key, "charge", row)
            return row
