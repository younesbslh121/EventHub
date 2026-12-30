from typing import Protocol


class EventUnitOfWork(Protocol):
    def transaction(self): ...


class RefundPolicy(Protocol):
    def allowed(self, order: dict, now: float) -> bool: ...
