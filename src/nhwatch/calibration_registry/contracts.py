from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import json
from typing import Any, Iterable


class CalibrationError(ValueError):
    """Raised when a calibration revision cannot participate in a diagnosis."""


@dataclass(frozen=True)
class CalibrationBinding:
    channel: str
    revision: int
    zero_span: Decimal = Decimal("2.0")
    issued_at: str = "2026-12-11"
    note: str = ""

    def __post_init__(self) -> None:
        channel = self.channel.strip()
        if channel not in {"A", "B", "lab"}:
            raise CalibrationError("invalid-channel")
        if int(self.revision) < 1:
            raise CalibrationError("invalid-binding")
        if self.zero_span < 0 or not self.zero_span.is_finite():
            raise CalibrationError("invalid-zero-span")
        if not self.issued_at:
            raise CalibrationError("missing-issue-date")

    def payload(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "revision": self.revision,
            "zero_span": format(self.zero_span, "f"),
            "issued_at": self.issued_at,
            "note": self.note,
        }


@dataclass(frozen=True)
class CalibrationIssue:
    channel: str
    revision: int
    reason: str

    def payload(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "revision": self.revision,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class CalibrationRegistry:
    bindings: tuple[CalibrationBinding, ...]

    def __post_init__(self) -> None:
        channels = [item.channel for item in self.bindings]
        if len(channels) != len(set(channels)):
            raise CalibrationError("duplicate-channel")

    def binding(self, channel: str) -> CalibrationBinding:
        for item in self.bindings:
            if item.channel == channel:
                return item
        raise CalibrationError(f"unknown-channel:{channel}")

    def accepts(self, channel: str, revision: int) -> bool:
        try:
            return self.binding(channel).revision == int(revision)
        except CalibrationError:
            return False

    def map(self) -> dict[str, int]:
        return {
            item.channel: item.revision
            for item in sorted(self.bindings, key=lambda entry: entry.channel)
        }

    def payload(self) -> dict[str, Any]:
        return {
            item.channel: item.payload()
            for item in sorted(self.bindings, key=lambda entry: entry.channel)
        }

    def digest(self) -> str:
        raw = json.dumps(self.map(), sort_keys=True, separators=(",", ":")).encode()
        return sha256(raw).hexdigest()

    def ensure_revision(self, channel: str, revision: int) -> CalibrationBinding:
        binding = self.binding(channel)
        if binding.revision != int(revision):
            raise CalibrationError(
                f"stale-calibration:{channel}:expected-{binding.revision}:got-{revision}"
            )
        return binding

    def zero_span(self, channel: str) -> Decimal:
        return self.binding(channel).zero_span

    def revisions(self) -> tuple[tuple[str, int], ...]:
        return tuple(sorted(self.map().items()))

    def covers(self, observations: Iterable[tuple[str, int]]) -> bool:
        return all(self.accepts(channel, revision) for channel, revision in observations)
