import uuid, time
from datetime import datetime, timezone
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel, Field, AwareDatetime
from shared.security import user, role, owner
from services.catalog.domain import available


class EventInput(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    city: str = Field(min_length=2, max_length=80)
    venue: str = Field(min_length=2, max_length=120)
    category: str = Field(min_length=2, max_length=60)
    date: AwareDatetime
    capacity: int = Field(gt=0, le=100000)
    prices: dict[str, int]
    description: str = Field(default="", max_length=2000)


def router(store):
    r = APIRouter()

    @r.get("/events")
    def events(
        request: Request,
        q: str = "",
        city: str = "",
        category: str = "",
        date: str = "",
        manage: bool = False,
    ):
        u = user(request) if manage else None
        with store.transaction() as tx:
            rows = tx.all("event")
        return [
            {**e, "available": available(e)}
            for e in rows
            if (
                e["status"] == "published"
                or (u and (u["role"] == "admin" or e["organizer"] == u["sub"]))
            )
            and q.lower() in e["title"].lower()
            and city.lower() in e["city"].lower()
            and category.lower() in e["category"].lower()
            and (not date or e["date"].startswith(date))
        ]

    @r.get("/events/{eid}")
    def event(eid: str, request: Request):
        with store.transaction() as tx:
            e = tx.get(eid)
        if not e:
            raise HTTPException(404, "Événement introuvable")
        if e["status"] != "published":
            owner(user(request), e["organizer"])
        return {**e, "available": available(e)}

    def validate(x):
        if x.date <= datetime.now(timezone.utc):
            raise HTTPException(422, "Date future requise")
        if not x.prices or any(
            not k or len(k) > 40 or v < 1 or v > 10000000 for k, v in x.prices.items()
        ):
            raise HTTPException(422, "Prix positifs en centimes requis")

    @r.post("/events", status_code=201)
    def create(x: EventInput, request: Request):
        u = user(request)
        role(u, "organizer", "admin")
        validate(x)
        e = {
            **x.model_dump(mode="json"),
            "id": str(uuid.uuid4()),
            "organizer": u["sub"],
            "status": "draft",
            "held": 0,
            "sold": 0,
            "created": time.time(),
        }
        with store.transaction() as tx:
            tx.put(e["id"], "event", e)
            tx.emit("CatalogChanged", e)
        return e

    @r.put("/events/{eid}")
    def edit(eid: str, x: EventInput, request: Request):
        u = user(request)
        role(u, "organizer", "admin")
        validate(x)
        with store.transaction() as tx:
            tx.lock(eid)
            e = tx.get(eid)
            if not e:
                raise HTTPException(404, "Introuvable")
            owner(u, e["organizer"])
            if e["sold"] or e["held"]:
                raise HTTPException(
                    409,
                    "Modification interdite après réservation : annuler si nécessaire",
                )
            e = {**e, **x.model_dump(mode="json"), "status": "draft"}
            tx.put(eid, "event", e)
            tx.emit("CatalogChanged", e)
        return e

    @r.post("/events/{eid}/{action}")
    def change(eid: str, action: str, request: Request):
        u = user(request)
        role(u, "organizer", "admin")
        with store.transaction() as tx:
            tx.lock(eid)
            e = tx.get(eid)
            if not e:
                raise HTTPException(404, "Introuvable")
            if action in ("approve", "suspend", "remove"):
                role(u, "admin")
            else:
                owner(u, e["organizer"])
            transitions = {
                "submit": ("draft", "pending"),
                "approve": ("pending", "published"),
                "suspend": ("published", "suspended"),
            }
            if action in transitions:
                before, after = transitions[action]
                if e["status"] != before:
                    raise HTTPException(409, "Transition invalide")
                e["status"] = after
            elif action in ("cancel", "remove"):
                e["status"] = "cancelled" if action == "cancel" else "removed"
                tx.emit(
                    "EventCancelled",
                    {
                        "event_id": eid,
                        "reason": "Annulation organisateur"
                        if action == "cancel"
                        else "Retrait administratif",
                    },
                )
            else:
                raise HTTPException(422, "Action inconnue")
            tx.put(eid, "event", e)
            tx.emit("CatalogChanged", e)
        return e

    return r
