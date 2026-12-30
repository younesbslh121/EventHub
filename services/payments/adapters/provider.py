from shared.http import call
from shared.resilience import Circuit, Unavailable


class HttpPaymentProvider:
    def __init__(self):
        self.circuit = Circuit()

    def charge(self, payload):
        def action():
            r = call("provider", "/charge", "POST", payload, timeout=0.5)
            r.raise_for_status()
            return r.json()

        try:
            return self.circuit.call(action)
        except Unavailable:
            # A timeout is ambiguous. Reconcile using the SAME payment key.
            r = call("provider", "/payments/" + payload["key"], timeout=1)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return {"status": "unavailable"}
            r.raise_for_status()

    def refund(self, key):
        def action():
            r = call("provider", "/refund", "POST", {"key": key}, timeout=0.5)
            r.raise_for_status()
            return r.json()

        return self.circuit.call(action)
