import time
from fastapi import APIRouter, Request, HTTPException, Header
from pydantic import BaseModel, Field
from shared.security import user, owner, role, internal
from services.orders.domain import replay


class OrderInput(BaseModel):
    event_id: str = Field(min_length=1, max_length=100)
    quantity: int = Field(ge=1, le=10)
    ticket_type: str = Field(default="Standard", max_length=40)
    payment_mode: str = "success"


def router(app):
    r = APIRouter()
    store = app.store

    @r.post("/orders", status_code=202)
    def create(
        x: OrderInput,
        request: Request,
        idempotency_key: str = Header(min_length=8, max_length=100),
    ):
        u = user(request)
        role(u, "attendee", "organizer", "admin")
        if x.payment_mode not in (
            "success",
            "decline",
            "timeout",
            "timeout_after_charge",
            "unavailable",
        ):
            raise HTTPException(422, "Mode inconnu")
        try:
            return app.create(
                u,
                x.event_id,
                x.quantity,
                x.ticket_type,
                idempotency_key,
                x.payment_mode,
            )
        except ValueError as ex:
            raise HTTPException(409, str(ex))

    @r.get("/orders")
    def orders(request: Request):
        u = user(request)
        with store.transaction() as tx:
            return [
                o
                for o in tx.all("order")
                if o["user_id"] == u["sub"] or u["role"] == "admin"
            ]

    @r.get("/orders/{oid}")
    def get(oid: str, request: Request):
        u = user(request)
        with store.transaction() as tx:
            o = tx.get(oid)
        if not o:
            raise HTTPException(404, "Commande introuvable")
        owner(u, o["user_id"])
        return o

    @r.get("/orders/{oid}/history")
    def history(oid: str, request: Request):
        get(oid, request)
        with store.transaction() as tx:
            return tx.stream(oid)

    @r.post("/orders/{oid}/cancel", status_code=202)
    def cancel(oid: str, request: Request):
        u = user(request)
        with store.transaction() as tx:
            tx.lock(oid)
            o = tx.get(oid)
            if not o:
                raise HTTPException(404, "Introuvable")
            owner(u, o["user_id"])
            if o["status"] == "CONFIRMED" and not app.refund_policy.allowed(
                o, time.time()
            ):
                raise HTTPException(409, "Annulation impossible après le début")
            return app.cancel_in(tx, o, "Annulation participant")

    @r.post("/admin/orders/replay")
    def rebuild(request: Request):
        role(user(request), "admin")
        with store.transaction() as tx:
            ids = list({e["aggregate"] for e in tx.history()})
        for oid in ids:
            with store.transaction() as tx:
                tx.lock(oid)
                tx.put(oid, "order", replay(tx.stream(oid)))
        return {"rebuilt": len(ids), "source": "immutable order event streams"}

    @r.get("/internal/orders/export")
    def export(request: Request):
        internal(request)
        with store.transaction() as tx:
            return tx.history()

    return r
