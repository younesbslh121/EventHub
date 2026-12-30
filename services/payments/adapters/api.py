from fastapi import APIRouter, Request
from shared.security import user


def router(store):
    r = APIRouter()

    @r.get("/payments")
    def payments(request: Request):
        u = user(request)
        with store.transaction() as tx:
            return [
                p
                for p in tx.all("payment")
                if p["user_id"] == u["sub"] or u["role"] == "admin"
            ]

    return r
