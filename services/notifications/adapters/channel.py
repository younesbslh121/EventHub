import os, httpx
from shared.resilience import Circuit


class LocalEmail:
    def send(self, key, message):
        return {"provider": "local-simulation", "id": key}


class ResendEmail:
    def __init__(self):
        self.circuit = Circuit()

    def send(self, key, message):
        def action():
            r = httpx.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": "Bearer " + os.environ["RESEND_API_KEY"],
                    "Idempotency-Key": key,
                },
                json={
                    "from": os.environ["EMAIL_FROM"],
                    "to": [message["to"]],
                    "subject": message["subject"],
                    "text": message["text"],
                },
                timeout=3,
            )
            r.raise_for_status()
            return {"provider": "resend", **r.json()}

        return self.circuit.call(action)


def channel():
    return ResendEmail() if os.getenv("EMAIL_MODE") == "resend" else LocalEmail()
