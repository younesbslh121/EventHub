import uuid
from sqlalchemy import select
from shared.store import Store, outbox
from services.catalog.application import Catalog
from services.orders.application import Orders
from services.tickets.application import Tickets
from services.reporting.application import Reporting


def msg(typ, d):
    return {"id": str(uuid.uuid4()), "type": typ, "data": d}


def emitted(store):
    import json

    with store.transaction() as tx:
        return [json.loads(x) for x in tx.c.execute(select(outbox.c.payload)).scalars()]


def test_duplicate_hold_does_not_decrement_twice():
    s = Store("sqlite:///:memory:")
    c = Catalog(s)
    with s.transaction() as tx:
        tx.put(
            "e",
            "event",
            {
                "id": "e",
                "status": "published",
                "capacity": 2,
                "held": 0,
                "sold": 0,
                "prices": {"Standard": 100},
                "title": "Test",
                "date": "2099-01-01",
                "organizer": "u",
            },
        )
    d = {"order_id": "o", "event_id": "e", "quantity": 1, "ticket_type": "Standard"}
    m = msg("ReserveSeats", d)
    c.handle(m)
    c.handle(m)
    c.handle(msg("ReserveSeats", d))
    with s.transaction() as tx:
        assert tx.get("e")["held"] == 1


def test_expired_hold_is_released_and_emits_compensation():
    s = Store("sqlite:///:memory:")
    c = Catalog(s, ttl=-1)
    with s.transaction() as tx:
        tx.put(
            "e",
            "event",
            {
                "id": "e",
                "status": "published",
                "capacity": 1,
                "held": 0,
                "sold": 0,
                "prices": {"Standard": 100},
                "title": "Test",
                "date": "2099-01-01",
                "organizer": "u",
            },
        )
    c.handle(
        msg(
            "ReserveSeats",
            {
                "order_id": "o",
                "event_id": "e",
                "quantity": 1,
                "ticket_type": "Standard",
            },
        )
    )
    c.tick()
    c.tick()
    with s.transaction() as tx:
        assert tx.get("e")["held"] == 0
    assert len([m for m in emitted(s) if m["type"] == "ReservationExpired"]) == 1


def test_ticket_revocation_before_issue_prevents_issuance():
    s = Store("sqlite:///:memory:")
    t = Tickets(s)
    d = {"order_id": "o"}
    t.handle(msg("RevokeTickets", d))
    t.handle(msg("IssueTickets", d))
    with s.transaction() as tx:
        assert tx.all("ticket") == []


def test_order_idempotency_payload_conflict():
    s = Store("sqlite:///:memory:")
    o = Orders(s)
    u = {"sub": "u", "email": "u@test.local"}
    a = o.create(u, "e", 1, "Standard", "same-key", "success")
    b = o.create(u, "e", 1, "Standard", "same-key", "success")
    assert a == b
    import pytest

    with pytest.raises(ValueError):
        o.create(u, "e", 2, "Standard", "same-key", "success")


def test_projection_replay_restores_deleted_model_and_no_side_effects():
    source = Store("sqlite:///:memory:")
    orders = Orders(source)
    o = orders.create(
        {"sub": "u", "email": "u@x.local"}, "e", 1, "Standard", "k", "success"
    )
    with source.transaction() as tx:
        orders.save(tx, o, "TicketsIssued", {"status": "CONFIRMED", "amount": 100})

    class Source:
        def export(self):
            with source.transaction() as tx:
                return tx.history()

    s = Store("sqlite:///:memory:")
    r = Reporting(s)
    assert r.rebuild(Source())["events_replayed"] == 2
    with s.transaction() as tx:
        assert tx.get(o["order_id"])["status"] == "CONFIRMED"
        tx.remove_kind("projection")
    r.rebuild(Source())
    with s.transaction() as tx:
        assert tx.get(o["order_id"])["amount"] == 100
    assert emitted(s) == []
