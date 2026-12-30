import os
from datetime import datetime, timedelta, timezone
from shared.security import password_hash


def seed(name, store):
    with store.transaction() as tx:
        if name == "gateway" and os.getenv("AUTH_MODE", "local") == "local":
            for role in ("attendee", "organizer", "admin"):
                email = role + "@eventhub.local"
                if not tx.get("user:" + email):
                    tx.put(
                        "user:" + email,
                        "user",
                        {
                            "id": role + "-demo",
                            "email": email,
                            "role": role,
                            "name": {
                                "attendee": "Younes",
                                "organizer": "Atlas Events",
                                "admin": "Administration",
                            }[role],
                            "password": password_hash("EventHub2026!"),
                            "blocked": False,
                        },
                    )
        if name == "catalog":
            for i, (title, city, category, price, capacity, days) in enumerate(
                [
                    ("Cloud & Code Summit", "Casablanca", "Conférence", 15000, 100, 30),
                    ("Jazz sous les étoiles", "Rabat", "Concert", 22000, 80, 40),
                    ("Atelier design produit", "Marrakech", "Atelier", 9500, 24, 20),
                    ("Run the City", "Casablanca", "Sport", 8000, 150, 50),
                ]
            ):
                eid = "event-" + str(i + 1)
                if tx.get(eid):
                    continue
                e = {
                    "id": eid,
                    "title": title,
                    "city": city,
                    "category": category,
                    "venue": {
                        "Casablanca": "Technopark",
                        "Rabat": "Théâtre Mohammed V",
                        "Marrakech": "Studio Medina",
                    }[city],
                    "date": (
                        datetime.now(timezone.utc) + timedelta(days=days)
                    ).isoformat(),
                    "capacity": capacity,
                    "prices": {"Standard": price, "Premium": price + 10000},
                    "organizer": os.getenv("SEED_ORGANIZER_ID", "organizer-demo"),
                    "status": "published",
                    "held": 0,
                    "sold": 0,
                    "description": "Une expérience à partager. Réservez votre place et retrouvez votre billet dans votre espace.",
                }
                tx.put(eid, "event", e)
                tx.emit("CatalogChanged", e)
