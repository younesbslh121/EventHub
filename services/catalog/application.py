import time
from services.catalog.domain import reserve, commit, release
from services.catalog.ports import UnitOfWork


class Catalog:
    def __init__(self, store: UnitOfWork, ttl=600):
        self.store = store
        self.ttl = ttl

    def handle(self, m):
        d = m["data"]
        oid = d["order_id"]
        eid = d["event_id"]
        with self.store.transaction() as tx:
            tx.lock(eid)
            if tx.seen(m["id"]):
                return
            e = tx.get(eid)
            r = tx.get("hold:" + oid)
            if m["type"] == "ReserveSeats":
                if r:
                    typ = "SeatsHeld" if r["status"] == "held" else "SeatsRejected"
                    tx.emit(
                        typ,
                        {**d, "reason": "Reservation already closed"}
                        if typ == "SeatsRejected"
                        else {**d, **r},
                    )
                else:
                    try:
                        if not e:
                            raise ValueError("Événement introuvable")
                        if d["ticket_type"] not in e["prices"]:
                            raise ValueError("Catégorie inconnue")
                        e = reserve(e, d["quantity"], time.time())
                        r = {
                            **d,
                            "status": "held",
                            "expires": time.time() + self.ttl,
                            "amount": e["prices"][d["ticket_type"]] * d["quantity"],
                            "title": e["title"],
                            "date": e["date"],
                            "organizer": e["organizer"],
                        }
                        tx.put(eid, "event", e)
                        tx.put("hold:" + oid, "hold", r)
                        tx.emit("SeatsHeld", r)
                    except ValueError as ex:
                        tx.emit("SeatsRejected", {**d, "reason": str(ex)})
            elif m["type"] == "CommitSeats":
                if r and r["status"] == "committed":
                    tx.emit("SeatsCommitted", d)
                elif (
                    r
                    and r["status"] == "held"
                    and r["expires"] > time.time()
                    and e["status"] == "published"
                ):
                    tx.put(eid, "event", commit(e, r["quantity"]))
                    tx.put("hold:" + oid, "hold", {**r, "status": "committed"})
                    tx.emit("SeatsCommitted", d)
                else:
                    tx.emit("SeatCommitFailed", d)
            elif m["type"] == "ReleaseSeats":
                if r and r["status"] in ("held", "committed") and e:
                    tx.put(
                        eid,
                        "event",
                        release(e, r["quantity"], r["status"] == "committed"),
                    )
                tx.put("hold:" + oid, "hold", {**(r or d), "status": "released"})
                tx.emit("SeatsReleased", d)
            if e:
                current = tx.get(eid)
                tx.emit("CatalogChanged", current)
            tx.remember(m["id"])

    def tick(self):
        with self.store.transaction() as tx:
            ids = [
                h["order_id"]
                for h in tx.all("hold")
                if h["status"] == "held" and h["expires"] <= time.time()
            ]
        for oid in ids:
            with self.store.transaction() as tx:
                r = tx.get("hold:" + oid, False)
                if not r:
                    continue
                tx.lock(r["event_id"])
                r = tx.get("hold:" + oid)
                if r["status"] != "held" or r["expires"] > time.time():
                    continue
                e = tx.get(r["event_id"])
                tx.put(e["id"], "event", release(e, r["quantity"], False))
                tx.put("hold:" + oid, "hold", {**r, "status": "expired"})
                tx.emit("ReservationExpired", r)
                tx.emit("CatalogChanged", tx.get(e["id"]))
