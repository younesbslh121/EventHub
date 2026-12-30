from services.reporting.domain import replay_projection as replay


class Reporting:
    def __init__(self, store):
        self.store = store

    def handle(self, m):
        with self.store.transaction() as tx:
            tx.lock("projection")
            if tx.seen(m["id"]):
                return
            d = m["data"]
            if m["type"] == "CatalogChanged":
                old = tx.get(d["id"])
                if not old or d.get("revision", 0) > old.get("revision", -1):
                    tx.put(d["id"], "event", d)
            else:
                old = tx.get(d["order_id"])
                if not old or d["version"] > old["version"]:
                    tx.put(d["order_id"], "projection", d)
            tx.remember(m["id"])

    def rebuild(self, source):
        # Projection lock is held during export, so queued consumers apply after snapshot.
        with self.store.transaction() as tx:
            tx.lock("projection")
            history = source.export()
            groups = {}
            for e in history:
                groups.setdefault(e["aggregate"], []).append(e)
            tx.remove_kind("projection")
            for oid, events in groups.items():
                tx.put(
                    oid,
                    "projection",
                    replay(sorted(events, key=lambda x: x["version"])),
                )
            return {
                "rebuilt": len(groups),
                "events_replayed": len(history),
                "source": "orders event store",
                "side_effects": 0,
            }
