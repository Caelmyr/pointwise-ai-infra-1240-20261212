from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
from typing import Any, Iterable


UNIT_FACTORS = {
    "mg/l": Decimal("1"),
    "ug/l": Decimal("0.001"),
    "ppm": Decimal("1"),
}
VALID_CHANNELS = {"A", "B", "lab"}
VALID_KINDS = {"sample", "zero"}


class ReadingError(ValueError):
    """Raised when a telemetry record violates the public intake contract."""


def parse_value(raw: object) -> Decimal:
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ReadingError("invalid-value") from exc
    if not value.is_finite() or value < 0:
        raise ReadingError("invalid-value")
    return value


def normalize_unit(value: Decimal, unit: str) -> Decimal:
    key = unit.strip().lower().replace("µ", "u")
    factor = UNIT_FACTORS.get(key)
    if factor is None:
        raise ReadingError(f"unsupported-unit:{unit}")
    return value * factor


@dataclass(frozen=True)
class AnalyzerReading:
    key: str
    channel: str
    batch_id: str
    kind: str
    value: Decimal
    calibration_revision: int
    evidence_revision: int = 1
    unit: str = "mg/L"
    source: str = "online"

    @classmethod
    def parse(cls, raw: dict[str, Any]) -> "AnalyzerReading":
        try:
            key = str(raw["key"]).strip()
            channel = str(raw["channel"]).strip()
            batch_id = str(raw["batch_id"]).strip()
            kind = str(raw["kind"]).strip().lower()
            unit = str(raw.get("unit", "mg/L"))
            source = str(raw.get("source", "online")).strip()
            calibration_revision = int(raw.get("calibration_revision", 0))
            evidence_revision = int(raw.get("evidence_revision", 1))
        except (KeyError, TypeError, ValueError) as exc:
            raise ReadingError("invalid-record") from exc
        if not key or not batch_id:
            raise ReadingError("empty-identity")
        if channel not in VALID_CHANNELS:
            raise ReadingError(f"invalid-channel:{channel}")
        if kind not in VALID_KINDS:
            raise ReadingError("invalid-kind")
        if channel == "lab" and kind != "sample":
            raise ReadingError("lab-zero-not-supported")
        if calibration_revision < 1 or evidence_revision < 1:
            raise ReadingError("invalid-revision")
        value = normalize_unit(parse_value(raw["value"]), unit)
        if not source:
            raise ReadingError("empty-source")
        return cls(
            key,
            channel,
            batch_id,
            kind,
            value,
            calibration_revision,
            evidence_revision,
            unit,
            source,
        )

    @property
    def identity(self) -> tuple[str, str, str, str, int]:
        return (
            self.batch_id,
            self.channel,
            self.kind,
            self.key,
            self.evidence_revision,
        )

    @property
    def source_identity(self) -> tuple[str, str, str, str]:
        return self.batch_id, self.channel, self.kind, self.key

    def canonical_payload(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "channel": self.channel,
            "batch_id": self.batch_id,
            "kind": self.kind,
            "value": format(self.value.normalize(), "f"),
            "calibration_revision": self.calibration_revision,
            "evidence_revision": self.evidence_revision,
            "unit": "mg/L",
            "source": self.source,
        }

    def payload(self) -> dict[str, Any]:
        return self.canonical_payload()

    def text(self) -> str:
        return json.dumps(self.canonical_payload(), sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class IntakeIssue:
    batch_id: str
    channel: str
    kind: str
    key: str
    evidence_revision: int
    reason: str

    def payload(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "channel": self.channel,
            "kind": self.kind,
            "key": self.key,
            "evidence_revision": self.evidence_revision,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class IntakeResult:
    readings: tuple[AnalyzerReading, ...]
    inserted: tuple[AnalyzerReading, ...]
    replayed: tuple[AnalyzerReading, ...]
    rejected: tuple[IntakeIssue, ...] = ()

    @property
    def accepted(self) -> tuple[AnalyzerReading, ...]:
        return tuple(sorted(self.inserted, key=lambda item: item.identity))

    def payload(self) -> dict[str, Any]:
        return {
            "inserted": len(self.inserted),
            "replayed": len(self.replayed),
            "rejected": len(self.rejected),
            "total": len(self.readings),
            "issues": [issue.payload() for issue in self.rejected],
        }

    def readings_for_batch(self, batch_id: str) -> tuple[AnalyzerReading, ...]:
        return tuple(sorted(
            (item for item in self.readings if item.batch_id == batch_id),
            key=lambda item: (item.batch_id, item.channel, item.kind, item.key),
        ))


def coerce_readings(
    rows: Iterable[AnalyzerReading | dict[str, Any]],
) -> tuple[AnalyzerReading, ...]:
    result = []
    for row in rows:
        result.append(row if isinstance(row, AnalyzerReading) else AnalyzerReading.parse(row))
    return tuple(result)
