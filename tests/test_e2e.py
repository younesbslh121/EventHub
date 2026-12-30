"""Real HTTP + PostgreSQL + RabbitMQ tests. Start Compose before running."""

import os, time, uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import httpx, pytest

BASE = os.getenv("BASE_URL", "http://localhost:8088") + "/api"
CREATED = []


@pytest.fixture(scope="module")
def clients():
    result = {}
    for role in ("attendee", "organizer", "admin"):
        c = httpx.Client(base_url=BASE + "/", timeout=20)
        token = c.post(
            "auth/login",
            json={"email": role + "@eventhub.local", "password": "EventHub2026!"},
        ).json()["access_token"]
        c.headers["Authorization"] = "Bearer " + token
        result[role] = c
    yield result
    for eid in CREATED:
        result["organizer"].post("events/" + eid + "/cancel")
    for c in result.values():
        c.close()


def event(clients, capacity=20):
    c = clients["organizer"]
    r = c.post(
        "events",
        json={
            "title": "Test " + uuid.uuid4().hex[:8],
            "city": "Casablanca",
            "venue": "Test venue",
            "category": "Atelier",
            "date": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
            "capacity": capacity,
            "prices": {"Standard": 10000},
        },
    )
    assert r.status_code == 201, r.text
    eid = r.json()["id"]
    CREATED.append(eid)
    assert c.post("events/" + eid + "/submit").status_code == 200
    assert clients["admin"].post("events/" + eid + "/approve").status_code == 200
    return eid


def book(c, eid, mode="success", key=None, quantity=1):
    r = c.post(
        "orders",
        headers={"Idempotency-Key": key or str(uuid.uuid4())},
        json={"event_id": eid, "quantity": quantity, "payment_mode": mode},
    )
    assert r.status_code == 202, r.text
    return r.json()["order_id"]


def wait(c, oid, wanted=("CONFIRMED", "CANCELLED"), seconds=35):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        r = c.get("orders/" + oid)
        assert r.status_code == 200, r.text
        o = r.json()
        if o["status"] in wanted:
            return o
        time.sleep(0.2)
    raise AssertionError("Saga timeout: " + str(o))


def eventually(fn, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if fn():
            return
        time.sleep(0.2)
    raise AssertionError("Condition not reached")


def test_success_document_checkin_and_refund(clients):
    c = clients["attendee"]
    eid = event(clients)
    oid = book(c, eid, quantity=2)
    assert wait(c, oid)["status"] == "CONFIRMED"
    ts = [t for t in c.get("tickets").json() if t["order_id"] == oid]
    assert len(ts) == 2
    eventually(lambda: c.get("tickets/" + ts[0]["id"] + "/document").status_code == 200)
    pdf = c.get("tickets/" + ts[0]["id"] + "/document")
    assert pdf.content.startswith(b"%PDF")
    assert (
        clients["organizer"]
        .post("tickets/check-in", json={"code": ts[0]["code"]})
        .status_code
        == 200
    )
    assert (
        clients["organizer"]
        .post("tickets/check-in", json={"code": ts[0]["code"]})
        .status_code
        == 409
    )
    assert c.post("orders/" + oid + "/cancel").status_code == 202
    assert wait(c, oid, ("CANCELLED",))["status"] == "CANCELLED"
    assert all(
        t["status"] == "revoked"
        for t in c.get("tickets").json()
        if t["order_id"] == oid
    )
    assert c.get("events/" + eid).json()["available"] == 20


@pytest.mark.parametrize("mode", ["decline", "timeout", "unavailable"])
def test_payment_failures_compensate(clients, mode):
    c = clients["attendee"]
    eid = event(clients)
    oid = book(c, eid, mode)
    assert wait(c, oid)["status"] == "CANCELLED"
    assert c.get("events/" + eid).json()["available"] == 20
    assert not [
        t
        for t in c.get("tickets").json()
        if t["order_id"] == oid and t["status"] == "valid"
    ]


def test_timeout_after_charge_reconciles_without_double_charge(clients):
    c = clients["attendee"]
    eid = event(clients)
    oid = book(c, eid, "timeout_after_charge")
    assert wait(c, oid)["status"] == "CONFIRMED"
    p = next(p for p in c.get("payments").json() if p["order_id"] == oid)
    assert p["charges"] == 1


def test_concurrent_reservations_never_oversell(clients):
    c = clients["attendee"]
    eid = event(clients, 5)
    with ThreadPoolExecutor(max_workers=12) as pool:
        ids = list(pool.map(lambda _: book(c, eid), range(12)))
    results = [wait(c, oid, seconds=60) for oid in ids]
    assert sum(o["status"] == "CONFIRMED" for o in results) == 5
    e = c.get("events/" + eid).json()
    assert e["sold"] == 5 and e["held"] == 0 and e["available"] == 0


def test_concurrent_idempotency_same_order(clients):
    c = clients["attendee"]
    eid = event(clients)
    key = str(uuid.uuid4())
    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(lambda _: book(c, eid, key=key), range(6)))
    assert len(set(ids)) == 1
    assert wait(c, ids[0])["status"] == "CONFIRMED"
    assert c.get("events/" + eid).json()["sold"] == 1


def test_event_cancel_refunds_every_order(clients):
    c = clients["attendee"]
    eid = event(clients)
    ids = [book(c, eid) for _ in range(2)]
    for oid in ids:
        assert wait(c, oid)["status"] == "CONFIRMED"
    assert clients["organizer"].post("events/" + eid + "/cancel").status_code == 200
    for oid in ids:
        assert wait(c, oid, ("CANCELLED",))["status"] == "CANCELLED"
    assert not [
        t
        for t in c.get("tickets").json()
        if t["event_id"] == eid and t["status"] == "valid"
    ]


def test_replay_matches_dashboard_and_preserves_tickets(clients):
    c = clients["admin"]
    time.sleep(1)
    before = c.get("dashboard").json()
    tickets = c.get("tickets").json()
    result = c.post("admin/replay")
    assert result.status_code == 200, result.text
    assert result.json()["events_replayed"] > 0
    assert c.get("dashboard").json() == before
    assert c.post("admin/orders/replay").status_code == 200
    assert c.post("admin/tickets/replay").status_code == 200
    assert c.get("tickets").json() == tickets


def test_security_and_input_validation(clients):
    c = clients["attendee"]
    assert httpx.get(BASE + "/orders").status_code == 401
    assert c.get("dashboard").status_code == 403
    assert c.post("admin/replay").status_code == 403
    assert (
        c.post(
            "orders",
            headers={"Idempotency-Key": "test-invalid"},
            json={"event_id": "x", "quantity": -1},
        ).status_code
        == 422
    )
    assert c.get("internal/orders/export").status_code == 404
    email = uuid.uuid4().hex + "@example.test"
    other = httpx.Client(base_url=BASE + "/", timeout=10)
    t = other.post(
        "auth/register",
        json={"email": email, "password": "LongTestPassword1", "name": "Test"},
    ).json()["access_token"]
    other.headers["Authorization"] = "Bearer " + t
    oid = book(c, event(clients))
    assert other.get("orders/" + oid).status_code == 403
    uid = other.get("auth/me").json()["sub"]
    assert (
        clients["admin"]
        .post("admin/users/" + uid + "/block", json={"blocked": True})
        .status_code
        == 200
    )
    assert other.get("orders").status_code == 403
    other.close()


def test_encoded_path_cannot_reach_internal_exports(clients):
    c = clients["attendee"]
    assert c.get("orders/%2e%2e/internal/orders/export").status_code == 404
