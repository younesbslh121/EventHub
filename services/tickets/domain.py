def replay(events):
    state = {}
    for e in events:
        if e.get("schema_version", 1) not in (1, 2):
            raise ValueError("Unsupported ticket event version")
        state.update(e["data"])
        state["version"] = e["version"]
    return state


def check_in(ticket):
    if ticket["status"] != "valid":
        raise ValueError("Billet déjà utilisé ou révoqué")
    return {"status": "used"}
