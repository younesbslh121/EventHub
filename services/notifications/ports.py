from typing import Protocol


class NotificationChannel(Protocol):
    def send(self, key: str, message: dict) -> dict: ...
