import ast, time
from pathlib import Path
import pytest
from services.catalog.domain import reserve, available, commit, release
from services.orders.domain import replay, transition, BeforeEventRefund
from services.tickets.domain import check_in
from services.provider.application import Provider
from shared.store import Store, Conflict, outbox
from sqlalchemy import select


def test_inventory_no_overselling():
    e = {"capacity": 1, "held": 0, "sold": 0, "status": "published"}
    e = reserve(e, 1)
    assert available(e) == 0
    with pytest.raises(ValueError):
        reserve(e, 1)
    e = commit(e, 1)
    assert e["sold"] == 1 and e["held"] == 0
    assert available(release(e, 1, True)) == 1


@pytest.mark.parametrize("quantity", [0, -1, 11])
def test_invalid_quantity(quantity):
    with pytest.raises(ValueError):
        reserve(
            {"capacity": 100, "held": 0, "sold": 0, "status": "published"}, quantity
        )


def test_replay_upcasts_v1_without_side_effects():
    events = [
        {
            "type": "OrderCreated",
            "version": 1,
            "schema_version": 1,
            "data": {"status": "RESERVING", "total_cents": 15000},
        },
        {
            "type": "PaymentSucceeded",
            "version": 2,
            "schema_version": 2,
            "data": {"status": "COMMITTING"},
        },
    ]
    assert replay(events) == {"status": "COMMITTING", "amount": 15000, "version": 2}
    assert "total_cents" in events[0]["data"]


def test_unknown_event_version_fails():
    with pytest.raises(ValueError):
        replay([{"schema_version": 99, "data": {}, "version": 1}])


def test_late_success_cannot_resurrect_cancelled_order():
    assert transition({"status": "CANCELLED"}, "PaymentSucceeded", {}) is None
    assert transition({"status": "CONFIRMED"}, "SeatsHeld", {}) is None


def test_double_checkin_rejected():
    assert check_in({"status": "valid"}) == {"status": "used"}
    for status in ["used", "revoked"]:
        with pytest.raises(ValueError):
            check_in({"status": status})


def test_refund_policy():
    p = BeforeEventRefund()
    assert p.allowed({"date": "2099-01-01T12:00:00+00:00"}, time.time())
    assert not p.allowed({"date": "2000-01-01T12:00:00+00:00"}, time.time())


def test_event_and_outbox_rollback_together():
    store = Store("sqlite:///:memory:")
    with pytest.raises(RuntimeError):
        with store.transaction() as tx:
            tx.append("x", "Created", {})
            tx.emit("Created", {})
            raise RuntimeError()
    with store.transaction() as tx:
        assert tx.stream("x") == []
        assert tx.c.execute(select(outbox)).all() == []


def test_optimistic_stream_version():
    store = Store("sqlite:///:memory:")
    with store.transaction() as tx:
        tx.append("x", "Created", {}, expected=0)
    with pytest.raises(Conflict):
        with store.transaction() as tx:
            tx.append("x", "Again", {}, expected=0)


def test_provider_refund_tombstone_prevents_late_charge():
    p = Provider(Store("sqlite:///:memory:"))
    p.refund("o")
    result, _ = p.charge({"key": "o", "mode": "success", "amount": 100})
    assert result["status"] == "refunded" and result["charges"] == 0


def test_provider_charge_and_refund_idempotent():
    p = Provider(Store("sqlite:///:memory:"))
    for _ in range(3):
        p.charge({"key": "o", "mode": "success", "amount": 100})
    for _ in range(3):
        r = p.refund("o")
    assert r["charges"] == 1 and r["refunds"] == 1


def test_domain_dependency_rule():
    forbidden = {"fastapi", "sqlalchemy", "httpx", "pika", "shared", "services"}
    for path in Path("services").glob("*/domain.py"):
        tree = ast.parse(path.read_text())
        for n in ast.walk(tree):
            names = (
                [a.name for a in n.names]
                if isinstance(n, ast.Import)
                else [n.module or ""]
                if isinstance(n, ast.ImportFrom)
                else []
            )
            assert not any(x.split(".")[0] in forbidden for x in names), str(path)


def test_past_event_cannot_be_reserved():
    with pytest.raises(ValueError):
        reserve(
            {
                "status": "published",
                "date": "2000-01-01T10:00:00+00:00",
                "capacity": 10,
                "held": 0,
                "sold": 0,
            },
            1,
            time.time(),
        )
