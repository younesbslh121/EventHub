import time
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel, Field
from shared.security import internal


class Charge(BaseModel):
    key: str
    amount: int = Field(gt=0)
    currency: str
    mode: str


class Refund(BaseModel):
    key: str


def router(app):
    r = APIRouter()

    @r.post("/charge")
    def charge(d: Charge, request: Request):
        internal(request)
        if d.mode == "unavailable":
            raise HTTPException(503, "Simulated provider outage")
        if d.mode == "timeout":
            time.sleep(1.2)
            raise HTTPException(504, "Simulated timeout before charge")
        result, created = app.charge(d.model_dump())
        if created and d.mode == "timeout_after_charge":
            time.sleep(1.2)
        return result

    @r.post("/refund")
    def refund(d: Refund, request: Request):
        internal(request)
        return app.refund(d.key)

    @r.get("/payments/{key}")
    def get(key: str, request: Request):
        internal(request)
        with app.store.transaction() as tx:
            p = tx.get(key)
        if not p:
            raise HTTPException(404, "Unknown payment")
        return p

    return r
