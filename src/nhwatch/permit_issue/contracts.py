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
        return bool(
            self.permit is not None
            and getattr(self.permit, "active")
            and getattr(self.permit, "mode") in {"normal", "conditional"}
        )

    def payload(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "issued": self.issued,
            "dispatchable": self.dispatchable,
            "permit": None if self.permit is None else self.permit.payload(),
            "reason": self.reason,
            "strategy": self.strategy,
            "rule_version": self.rule_version,
        }
