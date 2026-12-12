from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class IssueError(ValueError):
    """Raised when permit issuance cannot be completed safely."""


@dataclass(frozen=True)
class IssueRequest:
    batch_id: str
    strategy: str
    operator: str
    expected_rule_version: str = "outlet-release-2026.12"

    def __post_init__(self) -> None:
        if not self.batch_id or not self.operator:
            raise IssueError("invalid-issue-request")

    def payload(self) -> dict[str, str]:
        return {
            "batch_id": self.batch_id,
            "strategy": self.strategy,
            "operator": self.operator,
            "expected_rule_version": self.expected_rule_version,
        }


@dataclass(frozen=True)
class IssueResult:
    batch_id: str
    issued: bool
    permit: object | None
    reason: str
    strategy: str
    rule_version: str

    @property
    def dispatchable(self) -> bool:
        mode = getattr(self.permit, "mode", "")
        return bool(
            self.permit is not None
            and getattr(self.permit, "active")
            and mode in {"normal", "conditional"}
            and (mode != "conditional" or not getattr(self.permit, "credit", True))
        )

    @property
    def reservation(self) -> object | None:
        return self.permit if getattr(self.permit, "mode", "") == "hold" else None

    @property
    def mode(self) -> str | None:
        return None if self.permit is None else getattr(self.permit, "mode", None)

    def payload(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "issued": self.issued,
            "dispatchable": self.dispatchable,
            "mode": self.mode,
            "permit": None if self.permit is None else self.permit.payload(),
            "reservation": (
                None if self.reservation is None else self.reservation.payload()
            ),
            "reason": self.reason,
            "strategy": self.strategy,
            "rule_version": self.rule_version,
        }
