import uuid, secrets, time
from services.tickets.domain import replay


class Tickets:
    def __init__(self, store):
        self.store = store

    def save(self, tx, tid, typ, data):
        tx.append(tid, typ, data)
        t = replay(tx.stream(tid))
        tx.put(tid, "ticket", t)
        return t

    def handle(self, m):
        d = m["data"]
        oid = d["order_id"]
        with self.store.transaction() as tx:
            tx.lock(oid)
            if tx.seen(m["id"]):
                return
            if m["type"] == "IssueTickets":
                if tx.get("revoked:" + oid):
                    tx.remember(m["id"])
                    return
                for i in range(d["quantity"]):
                    tid = str(uuid.uuid5(uuid.NAMESPACE_URL, oid + ":ticket:" + str(i)))
                    if tx.get(tid):
                        continue
                    t = {
                        "id": tid,
                        "order_id": oid,
                        "event_id": d["event_id"],
                        "user_id": d["user_id"],
                        "organizer": d["organizer"],
                        "title": d["title"],
                        "date": d["date"],
                        "ticket_type": d["ticket_type"],
                        "code": secrets.token_urlsafe(24),
                        "status": "valid",
                        "created": time.time(),
                    }
                    self.save(tx, tid, "TicketIssued", t)
                    tx.emit("TicketIssued", t)
                tx.emit("TicketsIssued", d)
            else:
                tx.put("revoked:" + oid, "tombstone", {"order_id": oid})
                for t in tx.all("ticket"):
                    if t["order_id"] == oid and t["status"] != "revoked":
                        self.save(tx, t["id"], "TicketRevoked", {"status": "revoked"})
                tx.emit("TicketsRevoked", d)
            tx.remember(m["id"])
