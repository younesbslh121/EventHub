from typing import Protocol


class HistorySource(Protocol):
    def export(self) -> list[dict]: ...
