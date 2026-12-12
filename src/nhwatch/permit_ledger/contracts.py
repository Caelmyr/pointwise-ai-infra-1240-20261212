from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import json
from typing import Any


class StoreError(ValueError):
    """A stable persistence error that can be returned safely by the API."""


@dataclass(frozen=True)
class StoredPermit:
    permit_id: str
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

    @property
    def dispatchable(self) -> bool:
        return self.active and self.mode in {"normal", "conditional"}

    def payload(self) -> dict[str, Any]:
        return {
            "permit_id": self.permit_id,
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
        }

    @classmethod
    def from_row(cls, row: Any) -> "StoredPermit":
        upper = row["upper_bound"]
        return cls(
            row["permit_id"],
            row["batch_id"],
            row["mode"],
            bool(row["active"]),
            None if upper is None else Decimal(upper),
            Decimal(row["flow_limit"]),
            bool(row["credit"]),
            row["evidence_digest"],
            json.loads(row["calibration"]),
            row["strategy"],
            row["rule_version"],
            row["reason"],
        )


@dataclass(frozen=True)
class Receipt:
    receipt_id: str
    permit_id: str
    batch_id: str
    calibration_revision: int
    requested_flow: Decimal
    accepted_flow: Decimal
    declared_mode: str
    evidence_digest: str

    def payload(self) -> dict[str, Any]:
        return {
            "receipt_id": self.receipt_id,
            "permit_id": self.permit_id,
            "batch_id": self.batch_id,
            "calibration_revision": self.calibration_revision,
            "requested_flow": format(self.requested_flow, "f"),
            "accepted_flow": format(self.accepted_flow, "f"),
            "declared_mode": self.declared_mode,
            "evidence_digest": self.evidence_digest,
        }

    @classmethod
    def from_row(cls, row: Any) -> "Receipt":
        return cls(
            row["receipt_id"],
            row["permit_id"],
            row["batch_id"],
            int(row["calibration_revision"]),
            Decimal(row["requested_flow"]),
            Decimal(row["accepted_flow"]),
            row["declared_mode"],
            row["evidence_digest"],
        )


@dataclass(frozen=True)
class PersistedPolicy:
    strategy: str
    rule_version: str
    revision: int

    def payload(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "rule_version": self.rule_version,
            "revision": self.revision,
        }
