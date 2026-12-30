from typing import Protocol


class PaymentLedger(Protocol):
    def transaction(self): ...
