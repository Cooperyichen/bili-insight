from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class BiliError(Exception):
    code: str
    message: str
    details: dict[str, Any] | None = None
    retryable: bool = False
    status_code: int = 400

    def __str__(self) -> str:
        return self.message

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details or {},
                "retryable": self.retryable,
            },
        }


def error(code: str, message: str, **kwargs: Any) -> BiliError:
    return BiliError(code, message, kwargs or None)
