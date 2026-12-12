from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import json
from typing import Any


class ReviewError(ValueError):
    """Raised when a review request cannot be interpreted consistently."""


@dataclass(frozen=True)
class ReviewWindow:
    margin: Decimal = Decimal("0.02")
    conditional_ceiling: Decimal = Decimal("0.25")
    version: str = "outlet-review-2026.12"

    def __post_init__(self) -> None:
        if self.margin < 0 or not self.margin.is_finite():
            raise ReviewError("invalid-review-margin")
        if self.conditional_ceiling <= 0:
            raise ReviewError("invalid-conditional-ceiling")

    def payload(self) -> dict[str, str]:
        return {
            "margin": format(self.margin, "f"),
            "conditional_ceiling": format(self.conditional_ceiling, "f"),
            "version": self.version,
        }


@dataclass(frozen=True)
class EvidenceReview:
    batch_id: str
    status: str
    reason: str
    corrected_values: dict[str, Decimal]
    lab_value: Decimal | None
    balanced_value: Decimal | None
    upper_bound: Decimal | None
    conditional_window: bool
    calibration: dict[str, int]
    evidence_digest: str
    policy_version: str
    review_version: str
    isolated: tuple[dict[str, str], ...] = ()
    strategy: str = "strict-hold"
    release_mode: str = "hold"
    zero_states: dict[str, str] | None = None
    zero_variance: dict[str, str | None] | None = None

    def payload(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "status": self.status,
            "reason": self.reason,
            "corrected_values": {
                key: format(value, "f")
                for key, value in sorted(self.corrected_values.items())
            },
            "lab_value": None if self.lab_value is None else format(self.lab_value, "f"),
            "balanced_value": (
                None if self.balanced_value is None else format(self.balanced_value, "f")
            ),
            "upper_bound": (
                None if self.upper_bound is None else format(self.upper_bound, "f")
            ),
            "conditional_window": self.conditional_window,
            "calibration": dict(sorted(self.calibration.items())),
            "evidence_digest": self.evidence_digest,
            "policy_version": self.policy_version,
            "review_version": self.review_version,
            "isolated": list(self.isolated),
            "strategy": self.strategy,
            "release_mode": self.release_mode,
            "zero_states": dict(sorted((self.zero_states or {}).items())),
            "zero_variance": dict(sorted((self.zero_variance or {}).items())),
        }

    @property
    def complete(self) -> bool:
        return self.status == "complete"

    @property
    def awaits_lab(self) -> bool:
        return self.status == "awaiting-lab"

    def digest(self) -> str:
        raw = json.dumps(self.payload(), sort_keys=True, separators=(",", ":")).encode()
        return sha256(raw).hexdigest()


@dataclass(frozen=True)
class ReviewDecision:
    allowed: bool
    reason: str
    batch_id: str
    review_digest: str

    def payload(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "batch_id": self.batch_id,
            "review_digest": self.review_digest,
        }
