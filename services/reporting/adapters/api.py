from fastapi import APIRouter, Request
from shared.security import user, role
from shared.http import call
from services.reporting.domain import totals


class HttpHistorySource:
    def export(self):
        r = call("orders", "/internal/orders/export")
        r.raise_for_status()
        return r.json()


def router(app):
    r = APIRouter()

    @r.get("/dashboard")
    def dashboard(request: Request):
        u = user(request)
        role(u, "organizer", "admin")
        with app.store.transaction() as tx:
            return totals(
                tx.all("projection"),
                tx.all("event"),
                None if u["role"] == "admin" else u["sub"],
            )

    @r.post("/admin/replay")
    def replay(request: Request):
        role(user(request), "admin")
        return app.rebuild(HttpHistorySource())

    return r
