"""Event-sourced order aggregate: reducers and policies are framework-free."""

from datetime import datetime

TERMINAL = {"CONFIRMED", "CANCELLED", "FAILED"}
CANCELLING = {"CANCELLING", "RELEASING", "REFUNDING", "CANCELLED", "FAILED"}


def upcast(event):
    e = {**event, "data": dict(event["data"])}
    if e.get("schema_version", 1) == 1:
        if "total_cents" in e["data"]:
            e["data"]["amount"] = e["data"].pop("total_cents")
        e["schema_version"] = 2
    if e["schema_version"] != 2:
        raise ValueError("Unsupported event schema")
    return e


def replay(events):
    state = {}
    for raw in events:
        e = upcast(raw)
        state.update(e["data"])
        state["version"] = e["version"]
    return state


class BeforeEventRefund:
    def allowed(self, order, now):
        return (
            datetime.fromisoformat(order["date"].replace("Z", "+00:00")).timestamp()
            > now
        )


class AlwaysRefund:
    def allowed(self, order, now):
        return True


def transition(o, typ, d):
    """Returns state delta + one next command, or None for stale/duplicate messages."""
    s = o["status"]
    if s in CANCELLING:
        routes = {
            "TicketsRevoked": ("CANCELLING", "RELEASING", "ReleaseSeats"),
            "SeatsReleased": ("RELEASING", "REFUNDING", "RefundPayment"),
            "PaymentRefunded": ("REFUNDING", "CANCELLED", "OrderCancelled"),
        }
        if typ in routes and s == routes[typ][0]:
            return {"status": routes[typ][1]}, routes[typ][2]
        return None
    routes = {
        "SeatsHeld": ("RESERVING", "PAYMENT_PENDING", "ChargePayment"),
        "PaymentSucceeded": ("PAYMENT_PENDING", "COMMITTING", "CommitSeats"),
        "SeatsCommitted": ("COMMITTING", "ISSUING", "IssueTickets"),
        "TicketsIssued": ("ISSUING", "CONFIRMED", "OrderConfirmed"),
    }
    if typ in routes and s == routes[typ][0]:
        patch = {
            k: v
            for k, v in d.items()
            if k in ("amount", "title", "date", "organizer", "expires")
        }
        return {**patch, "status": routes[typ][1]}, routes[typ][2]
    if (
        typ
        in ("SeatsRejected", "PaymentFailed", "SeatCommitFailed", "ReservationExpired")
        and s != "CONFIRMED"
    ):
        return {"status": "CANCELLING", "reason": d.get("reason", typ)}, "RevokeTickets"
    return None
