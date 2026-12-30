"""Offline BaaS adapter contracts. These do NOT prove hosted account validation."""

import httpx
from services.gateway.adapters.auth import SupabaseAuth
from services.notifications.adapters.channel import ResendEmail
from functions.ticket_document.storage import SupabaseStorage
from functions.ticket_document.handler import handle
from shared.security import verify


def response(data=None, content=None):
    return httpx.Response(
        200,
        json=data,
        content=content,
        request=httpx.Request("POST", "https://example.test"),
    )


def test_supabase_auth_contract(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project.test")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "fake-anon")
    calls = []

    def post(url, **kw):
        calls.append((url, kw))
        return response({"access_token": "test"})

    monkeypatch.setattr(httpx, "post", post)
    assert SupabaseAuth().login("a@b.test", "password")["access_token"] == "test"
    assert calls[0][0].endswith("/auth/v1/token?grant_type=password")
    assert calls[0][1]["headers"]["apikey"] == "fake-anon"


def test_supabase_role_only_from_server_metadata(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://project.test")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "fake")
    monkeypatch.setattr(
        httpx.Client,
        "get",
        lambda *a, **kw: response(
            {"id": "u", "email": "a@b.test", "user_metadata": {"role": "admin"}}
        ),
    )
    assert verify("untrusted-token")["role"] == "attendee"


def test_private_storage_contract(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project.test")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "fake-service")
    calls = []

    def post(url, **kw):
        calls.append((url, kw))
        return response({"Key": "tickets/t.pdf"})

    monkeypatch.setattr(httpx, "post", post)
    SupabaseStorage().put("t.pdf", b"%PDF-test")
    assert calls[0][0].endswith("/storage/v1/object/tickets/t.pdf")
    assert calls[0][1]["headers"]["x-upsert"] == "true"
    assert calls[0][1]["headers"]["Content-Type"] == "application/pdf"


def test_resend_contract_preserves_idempotency(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "fake")
    monkeypatch.setenv("EMAIL_FROM", "tickets@example.test")
    calls = []

    def post(url, **kw):
        calls.append((url, kw))
        return response({"id": "mail"})

    monkeypatch.setattr(httpx, "post", post)
    r = ResendEmail().send(
        "order:confirmed", {"to": "a@b.test", "subject": "Test", "text": "Confirmed"}
    )
    assert r["provider"] == "resend"
    assert calls[0][1]["headers"]["Idempotency-Key"] == "order:confirmed"


def test_function_repeated_event_uses_same_private_key():
    class Storage:
        def __init__(self):
            self.files = {}

        def put(self, key, data):
            self.files[key] = data

    store = Storage()
    e = {
        "type": "TicketIssued",
        "data": {
            "id": "ticket-1",
            "title": "Test conférence",
            "date": "2099-01-01",
            "ticket_type": "Standard",
            "code": "random-unique-ticket-code",
        },
    }
    handle(e, store)
    handle(e, store)
    assert list(store.files) == ["ticket-1.pdf"]
    assert store.files["ticket-1.pdf"].startswith(b"%PDF")
