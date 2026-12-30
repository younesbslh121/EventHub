"""Pure inventory rules. Money is always an integer number of centimes."""

from datetime import datetime


def available(event):
    return event["capacity"] - event["held"] - event["sold"]


def reserve(event, quantity, now=None):
    if (
        now is not None
        and datetime.fromisoformat(event["date"].replace("Z", "+00:00")).timestamp()
        <= now
    ):
        raise ValueError("Événement déjà commencé")
    if event["status"] != "published":
        raise ValueError("Événement non disponible")
    if not 1 <= quantity <= 10:
        raise ValueError("Quantité entre 1 et 10")
    if available(event) < quantity:
        raise ValueError("Places insuffisantes")
    return {**event, "held": event["held"] + quantity}


def commit(event, quantity):
    return {**event, "held": event["held"] - quantity, "sold": event["sold"] + quantity}


def release(event, quantity, committed):
    return {
        **event,
        ("sold" if committed else "held"): event["sold" if committed else "held"]
        - quantity,
    }
