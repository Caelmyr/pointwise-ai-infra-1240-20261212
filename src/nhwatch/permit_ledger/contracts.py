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
    expected_evidence: str = ""
    pending: bool = False

    @property
    def dispatchable(self) -> bool:
        return self.active and self.mode in {"normal", "conditional"}

    @property
    def is_hold(self) -> bool:
        return self.mode == "hold"

    @property
    def is_conditional(self) -> bool:
        return self.mode == "conditional"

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
            "expected_evidence": self.expected_evidence,
            "pending": self.pending,
        }

    @classmethod
    def from_row(cls, row: Any) -> "StoredPermit":
        upper = row["upper_bound"]
        keys = row.keys()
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
            row["expected_evidence"] if "expected_evidence" in keys else "",
            bool(row["pending"]) if "pending" in keys else False,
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
    credit: bool = False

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
            "credit": self.credit,
        }

    @classmethod
    def from_row(cls, row: Any) -> "Receipt":
        keys = row.keys()
        return cls(
            row["receipt_id"],
            row["permit_id"],
            row["batch_id"],
            int(row["calibration_revision"]),
            Decimal(row["requested_flow"]),
            Decimal(row["accepted_flow"]),
            row["declared_mode"],
            row["evidence_digest"],
            bool(row["credit"]) if "credit" in keys else False,
        )


@dataclass(frozen=True)
class StoredReservation:
    """A batch-specific hold reservation that is never an executable permit."""

    reservation_id: str
    batch_id: str
    evidence_digest: str
    calibration: dict[str, int]
    expected_evidence: str
    rule_version: str
    strategy: str
    reason: str
    flow_limit: Decimal = Decimal("0")
    mode: str = "hold"
    active: bool = False
    credit: bool = False

    @property
    def dispatchable(self) -> bool:
        return False

    @property
    def permit_id(self) -> str:
        """Expose the reservation id under the dispatch identity field.

        The outlet still rejects it because ``dispatchable`` is always false
        and ``mode`` is ``hold``; the alias only keeps error reporting stable.
        """
        return self.reservation_id

    @property
    def upper_bound(self) -> None:
        return None

    def payload(self) -> dict[str, Any]:
        return {
            "reservation_id": self.reservation_id,
            "permit_id": self.reservation_id,
            "batch_id": self.batch_id,
            "mode": self.mode,
            "active": self.active,
            "dispatchable": False,
            "upper_bound": None,
            "flow_limit": format(self.flow_limit, "f"),
            "credit": self.credit,
            "evidence_digest": self.evidence_digest,
            "calibration": dict(sorted(self.calibration.items())),
            "strategy": self.strategy,
            "rule_version": self.rule_version,
            "reason": self.reason,
            "expected_evidence": self.expected_evidence,
            "pending": True,
        }

    @classmethod
    def from_row(cls, row: Any) -> "StoredReservation":
        return cls(
            row["reservation_id"],
            row["batch_id"],
            row["evidence_digest"],
            json.loads(row["calibration"]),
            row["expected_evidence"],
            row["rule_version"],
            row["strategy"],
            row["reason"],
            Decimal(row["flow_limit"]),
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
