"""Reproducible local evidence. Run from the repository after Compose is ready.
Creates demo purchases; briefly stops ONLY this project's tickets service.
No real payments, no hosted email in the default local configuration.
"""

import json, os, time, uuid, subprocess, urllib.request, urllib.error, math
from pathlib import Path

BASE = os.getenv("BASE_URL", "http://localhost:8088")
OUT = Path("docs")
OUT.mkdir(exist_ok=True)


def request(path, method="GET", data=None, token=None):
    headers = {"Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(
        BASE + "/api/" + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers=headers,
        method=method,
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw), dict(r.headers)


def login(role):
    return request(
        "auth/login",
        "POST",
        {"email": role + "@eventhub.local", "password": "EventHub2026!"},
    )[0]["access_token"]


def await_order(oid, token, wanted=("CONFIRMED", "CANCELLED"), timeout=45):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        o = request("orders/" + oid, token=token)[0]
        if o["status"] in wanted:
            return o
        time.sleep(0.15)
    raise RuntimeError("Order timed out: " + str(o))


def purchase(token, eid="event-1", mode="success", qty=1):
    return request(
        "orders",
        "POST",
        {"event_id": eid, "quantity": qty, "payment_mode": mode},
        token,
    )


def percentile(rows, p=0.95):
    return sorted(rows)[max(0, math.ceil(len(rows) * p) - 1)]


def main():
    admin = login("admin")
    organizer = login("organizer")
    # Hide earlier automated test fixtures while retaining their audit trails.
    for e in request("events?manage=true", token=admin)[0]:
        if e["title"].startswith("Test ") and e["status"] not in (
            "cancelled",
            "removed",
        ):
            request("events/" + e["id"] + "/cancel", "POST", token=organizer)
    email = "demo@eventhub.local"
    try:
        request(
            "auth/register",
            "POST",
            {
                "email": email,
                "password": "EventHub2026!",
                "name": "Younes · Démonstration",
            },
        )
    except urllib.error.HTTPError as ex:
        if ex.code != 409:
            raise
    token = request(
        "auth/login", "POST", {"email": email, "password": "EventHub2026!"}
    )[0]["access_token"]
    report = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": "Docker Compose local, PostgreSQL 15, RabbitMQ 4.1",
        "normal_run": [],
    }
    for i in range(20):
        start = time.monotonic()
        o, h = purchase(token)
        o = await_order(o["order_id"], token)
        history = request("orders/" + o["order_id"] + "/history", token=token)[0]
        dates = {e["type"]: e["created"] for e in history}
        report["normal_run"].append(
            {
                "order_id": o["order_id"],
                "status": o["status"],
                "seconds": round(time.monotonic() - start, 4),
                "payment_seconds": round(
                    dates["PaymentSucceeded"] - dates["SeatsHeld"], 4
                ),
                "trace_id": h.get("X-Trace-Id") or h.get("x-trace-id"),
            }
        )
        print(f"Normal booking {i + 1}/20: {o['status']}", flush=True)
    failures = {}
    for mode in ("decline", "timeout", "timeout_after_charge", "unavailable"):
        o, h = purchase(token, mode=mode)
        final = await_order(o["order_id"], token)
        failures[mode] = {
            "order_id": o["order_id"],
            "status": final["status"],
            "trace_id": h.get("X-Trace-Id") or h.get("x-trace-id"),
        }
    report["failures"] = failures
    subprocess.run(
        ["docker", "compose", "stop", "tickets"], check=True, stdout=subprocess.DEVNULL
    )
    try:
        o, h = purchase(token, eid="event-2")
        pending = await_order(o["order_id"], token, ("ISSUING",))
        report["service_outage"] = {
            "order_id": o["order_id"],
            "during_outage": pending["status"],
        }
    finally:
        subprocess.run(
            ["docker", "compose", "start", "tickets"],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    final = await_order(o["order_id"], token)
    report["service_outage"]["after_restart"] = final["status"]
    time.sleep(2)
    before = request("dashboard", token=admin)[0]
    replay = request("admin/replay", "POST", token=admin)[0]
    after = request("dashboard", token=admin)[0]
    report["replay"] = {
        **replay,
        "identical": before == after,
        "before": before,
        "after": after,
    }
    normal = report["normal_run"]
    report["slo"] = {
        "sample_size": len(normal),
        "booking_success_ratio": sum(x["status"] == "CONFIRMED" for x in normal)
        / len(normal),
        "booking_p95_seconds": percentile([x["seconds"] for x in normal]),
        "payment_p95_seconds": percentile([x["payment_seconds"] for x in normal]),
        "scope": "20 sequential valid requests; failure injections excluded; payment includes broker delay; client polling adds up to 150 ms to booking latency",
    }
    ts = request("tickets", token=token)[0]
    report["demo_ticket"] = next(t for t in ts if t["status"] == "valid")
    report["demo_email"] = email
    (OUT / "live-evidence.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2)
    )
    req = urllib.request.Request(
        BASE + "/api/tickets/" + report["demo_ticket"]["id"] + "/document",
        headers={"Authorization": "Bearer " + token},
    )
    with urllib.request.urlopen(req) as response:
        (OUT / "example-ticket.pdf").write_bytes(response.read())
    print(json.dumps(report["slo"], indent=2))
    print("Evidence written to docs/live-evidence.json")


if __name__ == "__main__":
    main()
