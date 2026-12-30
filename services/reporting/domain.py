def totals(orders, events, organizer=None):
    result = []
    for e in events:
        if organizer and e["organizer"] != organizer:
            continue
        confirmed = [
            o for o in orders if o["event_id"] == e["id"] and o["status"] == "CONFIRMED"
        ]
        result.append(
            {
                "event_id": e["id"],
                "status": e["status"],
                "title": e["title"],
                "city": e["city"],
                "capacity": e["capacity"],
                "remaining": e["capacity"] - e["held"] - e["sold"],
                "sold": sum(o["quantity"] for o in confirmed),
                "revenue": sum(o["amount"] for o in confirmed),
                "orders": len(confirmed),
            }
        )
    return result


def replay_projection(events):
    """Consumer-owned public event contract; no import of another service domain."""
    state = {}
    for e in events:
        d = dict(e["data"])
        if e.get("schema_version", 1) == 1 and "total_cents" in d:
            d["amount"] = d.pop("total_cents")
        if e.get("schema_version", 1) not in (1, 2):
            raise ValueError("Unsupported public schema")
        state.update(d)
        state["version"] = e["version"]
    return state
