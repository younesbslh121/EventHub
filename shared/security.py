import os, time, hashlib, secrets
import httpx, jwt
from fastapi import HTTPException, Request

SECRET = os.getenv("JWT_SECRET", "local-demo-secret-change-before-any-deployment")
INTERNAL = os.getenv("INTERNAL_TOKEN", "local-internal-change-before-any-deployment")


def internal(request: Request):
    if not secrets.compare_digest(
        request.headers.get("x-internal-token", ""), INTERNAL
    ):
        raise HTTPException(403, "Service authentication required")


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return (
        salt
        + ":"
        + hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 250000).hex()
    )


def password_ok(password, stored):
    return secrets.compare_digest(password_hash(password, stored.split(":")[0]), stored)


def issue(user):
    return jwt.encode(
        {
            "sub": user["id"],
            "role": user["role"],
            "email": user["email"],
            "name": user.get("name", ""),
            "exp": int(time.time()) + 3600,
            "iss": "eventhub-local",
            "aud": "eventhub",
        },
        SECRET,
        algorithm="HS256",
    )


def verify(token):
    if os.getenv("AUTH_MODE", "local") == "supabase":
        with httpx.Client(timeout=5) as client:
            r = client.get(
                os.environ["SUPABASE_URL"] + "/auth/v1/user",
                headers={
                    "apikey": os.environ["SUPABASE_ANON_KEY"],
                    "Authorization": "Bearer " + token,
                },
            )
        if r.status_code != 200:
            raise HTTPException(401, "Invalid or expired Supabase session")
        u = r.json()
        return {
            "sub": u["id"],
            "email": u["email"],
            "role": u.get("app_metadata", {}).get("role", "attendee"),
            "name": u.get("user_metadata", {}).get("name", ""),
        }
    try:
        return jwt.decode(
            token,
            SECRET,
            algorithms=["HS256"],
            issuer="eventhub-local",
            audience="eventhub",
        )
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Session invalide ou expirée")


def user(request: Request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not token:
        raise HTTPException(401, "Connexion requise")
    return verify(token)


def role(u, *roles):
    if u["role"] not in roles:
        raise HTTPException(403, "Action non autorisée")


def owner(u, uid):
    if u["sub"] != uid and u["role"] != "admin":
        raise HTTPException(403, "Cette ressource ne vous appartient pas")
