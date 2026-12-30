def registration_role():
    return "attendee"


def safe_profile(u):
    return {k: v for k, v in u.items() if k not in ("password", "exp", "iss", "aud")}
