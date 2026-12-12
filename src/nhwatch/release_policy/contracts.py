from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from hashlib import sha256
import json
from typing import Any


class PolicyError(ValueError):
    """Raised when a release strategy cannot produce a coherent obligation."""


class ReleaseStrategy(StrEnum):
    STRICT_HOLD = "strict-hold"
    CONDITIONAL = "conditional"


@dataclass(frozen=True)
class ReleasePolicy:
    strategy: ReleaseStrategy
    normal_flow: Decimal = Decimal("1000")
    conditional_flow: Decimal = Decimal("600")
    rule_version: str = "outlet-release-2026.12"

    def __post_init__(self) -> None:
        if self.normal_flow <= 0 or self.conditional_flow <= 0:
            raise PolicyError("invalid-flow-limit")
        if self.conditional_flow > self.normal_flow:
            raise PolicyError("conditional-flow-above-normal")
        if not self.rule_version:
            raise PolicyError("missing-rule-version")

    def payload(self) -> dict[str, str]:
        return {
            "strategy": self.strategy.value,
            "normal_flow": format(self.normal_flow, "f"),
            "conditional_flow": format(self.conditional_flow, "f"),
            "rule_version": self.rule_version,
        }


@dataclass(frozen=True)
class ReleasePermit:
    batch_id: str
    mode: str
    active: bool
    upper_bound: Decimal | None
    flow_limit: Decimal
    credit: bool
    evidence_digest: str
    calibration: dict[str, int]
    strategy: str
    rule_version: str
    reason: str
    expected_evidence: str = ""
    pending: bool = False

    def payload(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "mode": self.mode,
            "active": self.active,
            "upper_bound": (
                None if self.upper_bound is None else format(self.upper_bound, "f")
            ),
            "flow_limit": format(self.flow_limit, "f"),
            "credit": self.credit,
            "evidence_digest": self.evidence_digest,
            "calibration": dict(sorted(self.calibration.items())),
            "strategy": self.strategy,
            "rule_version": self.rule_version,
            "reason": self.reason,
            "expected_evidence": self.expected_evidence,
            "pending": self.pending,
        }

    @property
    def dispatchable(self) -> bool:
        return self.active and self.mode in {"normal", "conditional"}

    @property
    def conditional(self) -> bool:
        return self.mode == "conditional"

    @property
    def hold(self) -> bool:
        return self.mode == "hold"

    def digest(self) -> str:
        raw = json.dumps(self.payload(), sort_keys=True, separators=(",", ":")).encode()
        return sha256(raw).hexdigest()


@dataclass(frozen=True)
class ReleaseDecision:
    should_issue: bool
    permit: ReleasePermit | None
    explanation: str

    def payload(self) -> dict[str, Any]:
        return {
            "should_issue": self.should_issue,
            "permit": None if self.permit is None else self.permit.payload(),
            "explanation": self.explanation,
        }
