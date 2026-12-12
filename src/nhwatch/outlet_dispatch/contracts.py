from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any


class DispatchError(ValueError):
    """A stable rejection that keeps outlet state unchanged."""


@dataclass(frozen=True)
class DispatchRequest:
    permit_id: str
    batch_id: str
    calibration_revision: int
    declared_mode: str
    requested_flow: Decimal
    evidence_digest: str
    calibration: dict[str, int]

    @classmethod
    def parse(cls, raw: dict[str, Any]) -> "DispatchRequest":
        try:
            flow = Decimal(str(raw["requested_flow"]))
            revision = int(raw["calibration_revision"])
            permit_id = str(raw["permit_id"]).strip()
            batch_id = str(raw["batch_id"]).strip()
            # The declared mode is mandatory and must equal the permit mode.
            declared_mode = str(raw["declared_mode"]).strip().lower()
            evidence_digest = str(raw["evidence_digest"]).strip()
            calibration = {
                str(key): int(value)
                for key, value in dict(raw.get("calibration", {})).items()
            }
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise DispatchError("invalid-dispatch-request") from exc
        if not permit_id or not batch_id or not declared_mode or not evidence_digest:
            raise DispatchError("missing-dispatch-identity")
        if revision < 1 or not flow.is_finite():
            raise DispatchError("invalid-dispatch-number")
        return cls(
            permit_id,
            batch_id,
            revision,
            declared_mode,
            flow,
            evidence_digest,
            calibration,
        )

    def payload(self) -> dict[str, Any]:
        return {
            "permit_id": self.permit_id,
            "batch_id": self.batch_id,
            "calibration_revision": self.calibration_revision,
            "declared_mode": self.declared_mode,
            "requested_flow": format(self.requested_flow, "f"),
            "evidence_digest": self.evidence_digest,
            "calibration": dict(sorted(self.calibration.items())),
        }


@dataclass(frozen=True)
class DispatchResult:
    accepted: bool
    reason: str
    receipt: object | None
    accepted_flow: Decimal

    def payload(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "reason": self.reason,
            "receipt": None if self.receipt is None else self.receipt.payload(),
            "accepted_flow": format(self.accepted_flow, "f"),
        }
