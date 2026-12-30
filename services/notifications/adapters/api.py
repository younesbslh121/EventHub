from fastapi import APIRouter, Request
from shared.security import user


def router(store):
    r = APIRouter()

    @r.get("/notifications")
    def list_messages(request: Request):
        u = user(request)
        with store.transaction() as tx:
            return [
                n
                for n in tx.all("notification")
                if n["user_id"] == u["sub"] or u["role"] == "admin"
            ]

    return r
