from typing import Protocol


class UnitOfWork(Protocol):
    def transaction(self): ...
