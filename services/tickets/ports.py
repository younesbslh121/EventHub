from typing import Protocol


class TicketEventStore(Protocol):
    def transaction(self): ...
