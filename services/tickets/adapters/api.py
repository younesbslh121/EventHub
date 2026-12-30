from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel, Field
from shared.security import user, role, owner
from services.tickets.domain import check_in, replay


class Scan(BaseModel):
    code: str = Field(min_length=10, max_length=100)


def router(app):
    r = APIRouter()
    store = app.store

    @r.get("/tickets")
    def tickets(request: Request):
        u = user(request)
        with store.transaction() as tx:
            return [
                t
                for t in tx.all("ticket")
                if t["user_id"] == u["sub"] or u["role"] == "admin"
            ]

    @r.post("/tickets/check-in")
    def scan(d: Scan, request: Request):
        u = user(request)
        role(u, "organizer", "admin")
        with store.transaction() as tx:
            found = next((t for t in tx.all("ticket") if t["code"] == d.code), None)
            if not found:
                raise HTTPException(404, "Billet inconnu")
            tx.lock(found["order_id"])
            t = tx.get(found["id"])
            owner(u, t["organizer"])
            try:
                patch = check_in(t)
            except ValueError as ex:
                raise HTTPException(409, str(ex))
            return app.save(tx, t["id"], "TicketCheckedIn", patch)

    @r.get("/tickets/{tid}")
    def get(tid: str, request: Request):
        u = user(request)
        with store.transaction() as tx:
            t = tx.get(tid)
        if not t:
            raise HTTPException(404, "Introuvable")
        owner(u, t["user_id"])
        return t

    @r.get("/tickets/{tid}/history")
    def history(tid: str, request: Request):
        get(tid, request)
        with store.transaction() as tx:
            return tx.stream(tid)

    @r.post("/admin/tickets/replay")
    def rebuild(request: Request):
        role(user(request), "admin")
        with store.transaction() as tx:
            ids = list({e["aggregate"] for e in tx.history()})
        for tid in ids:
            with store.transaction() as tx:
                history = tx.stream(tid)
                t = replay(history)
                tx.lock(t["order_id"])
                t = replay(tx.stream(tid))
                tx.put(tid, "ticket", t)
        return {"rebuilt": len(ids)}

    return r
