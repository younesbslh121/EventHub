import os, uuid
import httpx
from fastapi import APIRouter, Request, HTTPException, Response
from pydantic import BaseModel, Field
from shared.security import user, role, INTERNAL
from shared.http import call
from services.gateway.domain import safe_profile
from services.gateway.adapters.auth import SupabaseAuth, LocalAuth
from services.gateway.application import Identity


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=200)
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(default="Participant", max_length=80)


class Profile(BaseModel):
    name: str = Field(min_length=2, max_length=80)


class Block(BaseModel):
    blocked: bool


def router(store):
    r = APIRouter()
    identity = Identity(
        SupabaseAuth() if os.getenv("AUTH_MODE") == "supabase" else LocalAuth(store)
    )

    @r.get("/config")
    def config():
        return {
            "auth": os.getenv("AUTH_MODE", "local"),
            "storage": os.getenv("STORAGE_MODE", "local"),
            "email": os.getenv("EMAIL_MODE", "local"),
            "demo": True,
        }

    @r.post("/auth/register", status_code=201)
    def register(d: Credentials):
        return identity.register(d.email, d.password, d.name)

    @r.post("/auth/login")
    def login(d: Credentials):
        return identity.login(d.email, d.password)

    @r.get("/auth/me")
    def me(request: Request):
        return safe_profile(user(request))

    @r.put("/auth/profile")
    def profile(d: Profile, request: Request):
        u = user(request)
        if os.getenv("AUTH_MODE") == "supabase":
            response = httpx.put(
                os.environ["SUPABASE_URL"] + "/auth/v1/user",
                headers={
                    "apikey": os.environ["SUPABASE_ANON_KEY"],
                    "Authorization": request.headers["authorization"],
                },
                json={"data": {"name": d.name}},
                timeout=5,
            )
            response.raise_for_status()
            return {"name": d.name}
        with store.transaction() as tx:
            old = tx.get("user:" + u["email"])
            old["name"] = d.name
            tx.put("user:" + u["email"], "user", old)
        return {"name": d.name}

    @r.get("/admin/users")
    def users(request: Request):
        role(user(request), "admin")
        if os.getenv("AUTH_MODE") == "supabase":
            response = httpx.get(
                os.environ["SUPABASE_URL"] + "/auth/v1/admin/users",
                headers={
                    "apikey": os.environ["SUPABASE_SERVICE_ROLE_KEY"],
                    "Authorization": "Bearer "
                    + os.environ["SUPABASE_SERVICE_ROLE_KEY"],
                },
                timeout=5,
            )
            response.raise_for_status()
            return response.json()["users"]
        with store.transaction() as tx:
            return [safe_profile(u) for u in tx.all("user")]

    @r.post("/admin/users/{uid}/block")
    def block(uid: str, d: Block, request: Request):
        u = user(request)
        role(u, "admin")
        if uid == u["sub"]:
            raise HTTPException(409, "Impossible de bloquer votre propre compte")
        with store.transaction() as tx:
            tx.put("blocked:" + uid, "blocked", {"id": uid, "blocked": d.blocked})
        if os.getenv("AUTH_MODE") == "supabase":
            key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
            response = httpx.put(
                os.environ["SUPABASE_URL"] + "/auth/v1/admin/users/" + uid,
                headers={"apikey": key, "Authorization": "Bearer " + key},
                json={"ban_duration": "876000h" if d.blocked else "none"},
                timeout=5,
            )
            response.raise_for_status()
        else:
            with store.transaction() as tx:
                found = next((x for x in tx.all("user") if x["id"] == uid), None)
                if not found:
                    raise HTTPException(404, "Utilisateur inconnu")
                found["blocked"] = d.blocked
                tx.put("user:" + found["email"], "user", found)
        return {"id": uid, "blocked": d.blocked}

    @r.get("/system/health")
    def health(request: Request):
        role(user(request), "admin")
        result = {}
        for service in (
            "catalog",
            "orders",
            "payments",
            "tickets",
            "reporting",
            "notifications",
            "ticket-function",
            "provider",
        ):
            try:
                result[service] = call(service, "/health", timeout=2).json()
            except Exception:
                result[service] = {"status": "unavailable"}
        return result

    @r.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
    async def proxy(path: str, request: Request):
        if (
            any(segment in (".", "..") for segment in path.split("/"))
            or chr(92) in path
        ):
            raise HTTPException(404)
        if path.startswith("internal/"):
            raise HTTPException(404)
        public = (
            path == "events"
            and request.method == "GET"
            and request.query_params.get("manage") not in ("true", "1")
        )
        if not public:
            u = user(request)
            with store.transaction() as tx:
                blocked = tx.get("blocked:" + u["sub"])
            if blocked and blocked["blocked"]:
                raise HTTPException(403, "Compte bloqué")
        if path.startswith("events"):
            service = "catalog"
        elif path.startswith("orders") or path.startswith("admin/orders"):
            service = "orders"
        elif path.startswith("tickets") or path.startswith("admin/tickets"):
            service = "tickets"
        elif path.startswith("payments"):
            service = "payments"
        elif path.startswith("dashboard") or path == "admin/replay":
            service = "reporting"
        elif path.startswith("notifications"):
            service = "notifications"
        else:
            raise HTTPException(404)
        if path.startswith("tickets/") and path.endswith("/document"):
            tid = path.split("/")[1]
            try:
                uuid.UUID(tid)
            except ValueError:
                raise HTTPException(422, "Identifiant invalide")
            permitted = call(
                "tickets", "/tickets/" + tid, token=request.headers.get("authorization")
            )
            if permitted.status_code != 200:
                return Response(
                    permitted.content,
                    status_code=permitted.status_code,
                    media_type="application/json",
                )
            doc = call("ticket-function", "/documents/" + tid, timeout=6)
            return Response(
                doc.content,
                status_code=doc.status_code,
                media_type=doc.headers.get("content-type", "application/pdf"),
                headers={
                    "Content-Disposition": 'attachment; filename="billet-'
                    + tid
                    + '.pdf"'
                },
            )
        from opentelemetry.propagate import inject

        headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() in ("authorization", "content-type", "idempotency-key")
        }
        headers["x-internal-token"] = INTERNAL
        inject(headers)
        url = (
            os.getenv(service.upper() + "_URL", "http://" + service + ":8000")
            + "/"
            + path
        )
        async with httpx.AsyncClient(timeout=15) as client:
            try:
                response = await client.request(
                    request.method,
                    url,
                    params=request.query_params,
                    content=await request.body(),
                    headers=headers,
                )
            except httpx.TransportError:
                raise HTTPException(503, "Service momentanément indisponible")
        return Response(
            response.content,
            status_code=response.status_code,
            media_type=response.headers.get("content-type", "application/json"),
        )

    return r
