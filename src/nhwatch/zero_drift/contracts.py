from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import json
from typing import Any


@dataclass(frozen=True)
class DriftPolicy:
    consistency_limit: Decimal = Decimal("0.15")
    agreement_limit: Decimal = Decimal("0.15")
    zero_span_factor: Decimal = Decimal("1.05")
    version: str = "zero-water-2026.12"

    def __post_init__(self) -> None:
        if self.consistency_limit <= 0 or self.agreement_limit <= 0:
            raise ValueError("invalid-drift-limit")
        if self.zero_span_factor < 1:
            raise ValueError("invalid-zero-span-factor")
        if not self.version:
            raise ValueError("missing-policy-version")

    def payload(self) -> dict[str, str]:
        return {
            "consistency_limit": format(self.consistency_limit, "f"),
            "agreement_limit": format(self.agreement_limit, "f"),
            "zero_span_factor": format(self.zero_span_factor, "f"),
            "version": self.version,
        }


@dataclass(frozen=True)
class BatchDiagnosis:
    batch_id: str
    channel_values: dict[str, Decimal]
    zero_values: dict[str, Decimal]
    lab_value: Decimal | None
    state: str
    reason: str
    calibration: dict[str, int]
    evidence_digest: str
    balanced_value: Decimal | None
    isolated: tuple[dict[str, str], ...] = ()
    policy_version: str = "zero-water-2026.12"
    zero_states: dict[str, str] | None = None
    zero_variance: dict[str, str | None] | None = None

    def payload(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "channel_values": {
                key: format(value, "f")
                for key, value in sorted(self.channel_values.items())
            },
            "zero_values": {
                key: format(value, "f")
                for key, value in sorted(self.zero_values.items())
            },
            "lab_value": None if self.lab_value is None else format(self.lab_value, "f"),
            "balanced_value": (
                None if self.balanced_value is None else format(self.balanced_value, "f")
            ),
            "state": self.state,
            "reason": self.reason,
            "calibration": dict(sorted(self.calibration.items())),
            "evidence_digest": self.evidence_digest,
            "isolated": list(self.isolated),
            "policy_version": self.policy_version,
            "zero_states": dict(sorted((self.zero_states or {}).items())),
            "zero_variance": dict(sorted((self.zero_variance or {}).items())),
        }

    @property
    def complete(self) -> bool:
        return self.state == "normal"

    @property
    def waits_for_lab(self) -> bool:
        return self.state == "blind" and self.reason == "missing-lab"

    def digest(self) -> str:
        value = json.dumps(self.payload(), sort_keys=True, separators=(",", ":")).encode()
        return sha256(value).hexdigest()


@dataclass(frozen=True)
class ChannelCorrection:
    channel: str
    sample: Decimal
    zero: Decimal
    corrected: Decimal
    calibration_revision: int

    def payload(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "sample": format(self.sample, "f"),
            "zero": format(self.zero, "f"),
            "corrected": format(self.corrected, "f"),
            "calibration_revision": self.calibration_revision,
        }
