import os
from pathlib import Path
import httpx


class LocalStorage:
    def __init__(self):
        self.root = Path(os.getenv("DOCUMENT_DIR", "/data/tickets"))
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, key, data):
        # Same deterministic key: duplicate deliveries replace the same artifact.
        import tempfile

        with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as f:
            f.write(data)
            tmp = f.name
        os.replace(tmp, self.root / key)

    def get(self, key):
        return (self.root / key).read_bytes()


class SupabaseStorage:
    def __init__(self):
        self.base = (
            os.environ["SUPABASE_URL"]
            + "/storage/v1/object/"
            + os.getenv("SUPABASE_BUCKET", "tickets")
            + "/"
        )
        key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
        self.headers = {"Authorization": "Bearer " + key, "apikey": key}

    def put(self, key, data):
        r = httpx.post(
            self.base + key,
            headers={
                **self.headers,
                "Content-Type": "application/pdf",
                "x-upsert": "true",
            },
            content=data,
            timeout=5,
        )
        r.raise_for_status()

    def get(self, key):
        r = httpx.get(self.base + key, headers=self.headers, timeout=5)
        r.raise_for_status()
        return r.content


def storage():
    return (
        SupabaseStorage() if os.getenv("STORAGE_MODE") == "supabase" else LocalStorage()
    )
