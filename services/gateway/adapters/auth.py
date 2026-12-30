import os, uuid, httpx
from fastapi import HTTPException
from shared.security import password_hash, password_ok, issue


class SupabaseAuth:
    def request(self, path, data):
        r = httpx.post(
            os.environ["SUPABASE_URL"] + "/auth/v1/" + path,
            headers={"apikey": os.environ["SUPABASE_ANON_KEY"]},
            json=data,
            timeout=5,
        )
        if r.status_code >= 400:
            raise HTTPException(400, "Authentification refusée par Supabase")
        return r.json()

    def login(self, email, password):
        return self.request(
            "token?grant_type=password", {"email": email, "password": password}
        )

    def register(self, email, password, name):
        return self.request(
            "signup", {"email": email, "password": password, "data": {"name": name}}
        )


class LocalAuth:
    def __init__(self, store):
        self.store = store

    def login(self, email, password):
        with self.store.transaction() as tx:
            u = tx.get("user:" + email.lower())
        if not u or u.get("blocked") or not password_ok(password, u["password"]):
            raise HTTPException(401, "Identifiants incorrects ou compte bloqué")
        return {"access_token": issue(u), "token_type": "bearer"}

    def register(self, email, password, name):
        email = email.lower()
        with self.store.transaction() as tx:
            tx.lock(email)
            if tx.get("user:" + email):
                raise HTTPException(409, "Compte déjà existant")
            u = {
                "id": str(uuid.uuid4()),
                "email": email,
                "name": name,
                "role": "attendee",
                "password": password_hash(password),
                "blocked": False,
            }
            tx.put("user:" + email, "user", u)
        return {"access_token": issue(u), "token_type": "bearer"}
