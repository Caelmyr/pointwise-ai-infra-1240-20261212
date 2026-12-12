from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from typing import Iterable

from .contracts import AnalyzerReading, IntakeIssue, IntakeResult, ReadingError, coerce_readings


def normalize_readings(
    rows: Iterable[AnalyzerReading | dict],
    existing: Iterable[AnalyzerReading] = (),
) -> IntakeResult:
    """Merge a reordered delivery without allowing stale or conflicting data to win."""
    known: dict[tuple[str, str, str, str, int], AnalyzerReading] = {
        item.identity: item for item in existing
    }
    inserted: dict[tuple[str, str, str, str, int], AnalyzerReading] = {}
    replayed: dict[tuple[str, str, str, str, int], AnalyzerReading] = {}
    rejected: dict[tuple[str, str, str, str, int], IntakeIssue] = {}

    for reading in coerce_readings(rows):
        identity = reading.identity
        prior = known.get(identity)
        if prior is None:
            known[identity] = reading
            inserted[identity] = reading
            continue
        if prior.text() == reading.text():
            replayed[identity] = reading
            continue
        rejected[identity] = IntakeIssue(
            reading.batch_id,
            reading.channel,
            reading.kind,
            reading.key,
            reading.evidence_revision,
            "conflicting-evidence-revision",
        )

    ordered = tuple(sorted(
        known.values(),
        key=lambda item: (
            item.batch_id,
            item.channel,
            item.kind,
            item.key,
            item.evidence_revision,
        ),
    ))
    return IntakeResult(
        ordered,
        tuple(sorted(inserted.values(), key=lambda item: item.identity)),
        tuple(sorted(replayed.values(), key=lambda item: item.identity)),
        tuple(sorted(
            rejected.values(),
            key=lambda item: (
                item.batch_id,
                item.channel,
                item.kind,
                item.key,
                item.evidence_revision,
                item.reason,
            ),
        )),
    )


def current_readings(rows: Iterable[AnalyzerReading]) -> tuple[AnalyzerReading, ...]:
    """Select the greatest evidence revision for every source record key."""
    latest: dict[tuple[str, str, str, str], AnalyzerReading] = {}
    for reading in rows:
        identity = reading.source_identity
        previous = latest.get(identity)
        if previous is None or reading.evidence_revision > previous.evidence_revision:
            latest[identity] = reading
    return tuple(sorted(
        latest.values(),
        key=lambda item: (item.batch_id, item.channel, item.kind, item.key),
    ))


def group_by_batch(
    rows: Iterable[AnalyzerReading],
) -> dict[str, tuple[AnalyzerReading, ...]]:
    grouped: dict[str, list[AnalyzerReading]] = defaultdict(list)
    for reading in current_readings(rows):
        grouped[reading.batch_id].append(reading)
    return {
        batch_id: tuple(sorted(values, key=lambda item: (item.channel, item.kind, item.key)))
        for batch_id, values in sorted(grouped.items())
    }


def channel_index(rows: Iterable[AnalyzerReading]) -> dict[str, dict[str, AnalyzerReading]]:
    """Pick one deterministic reading per channel role.

    When a role has several keys (for example repeated zero-water samples), the
    greatest evidence revision wins and the lexicographically smallest key breaks
    ties. Delivery order therefore never changes the selected record.
    """
    index: dict[str, dict[str, AnalyzerReading]] = {}
    ordered = sorted(
        current_readings(rows),
        key=lambda item: (item.evidence_revision, item.key),
        reverse=True,
    )
    for reading in ordered:
        index.setdefault(reading.channel, {}).setdefault(reading.kind, reading)
    return index


def missing_roles(rows: Iterable[AnalyzerReading]) -> tuple[str, ...]:
    index = channel_index(rows)
    missing = []
    for channel in ("A", "B"):
        for kind in ("sample", "zero"):
            if kind not in index.get(channel, {}):
                missing.append(f"{channel}:{kind}")
    if "sample" not in index.get("lab", {}):
        missing.append("lab:sample")
    return tuple(missing)


def evidence_fingerprint(rows: Iterable[AnalyzerReading]) -> str:
    """Stable digest invariant under a common online sample/zero-water shift.

    Online anchors (zero-water records) are hashed relative to the smallest
    anchor in the view, so shifting every sample and zero by one constant
    leaves the digest unchanged while a relative change in any single channel's
    zero level is still detected. Lab evidence has no zero-water channel and is
    hashed at its absolute value.
    """
    current = current_readings(rows)
    zeroes = [
        reading.value
        for reading in current
        if reading.channel in {"A", "B"} and reading.kind == "zero"
    ]
    anchor = min(zeroes) if zeroes else Decimal(0)
    canonical = []
    for reading in sorted(
        current,
        key=lambda item: (
            item.batch_id,
            item.channel,
            item.kind,
            item.key,
            item.evidence_revision,
        ),
    ):
        entry = {
            "key": reading.key,
            "channel": reading.channel,
            "batch_id": reading.batch_id,
            "kind": reading.kind,
            "calibration_revision": reading.calibration_revision,
            "evidence_revision": reading.evidence_revision,
            "unit": "mg/L",
            "source": reading.source,
        }
        if reading.channel in {"A", "B"}:
            entry["relative_to_anchor"] = format(
                (reading.value - anchor).normalize(), "f"
            )
        else:
            entry["value"] = format(reading.value.normalize(), "f")
        canonical.append(entry)
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    return sha256(payload).hexdigest()


def require_complete_matrix(rows: Iterable[AnalyzerReading]) -> None:
    missing = missing_roles(rows)
    if missing:
        raise ReadingError("missing-evidence:" + ",".join(missing))


def split_online_and_lab(
    rows: Iterable[AnalyzerReading],
) -> tuple[tuple[AnalyzerReading, ...], tuple[AnalyzerReading, ...]]:
    current = current_readings(rows)
    online = tuple(item for item in current if item.channel in {"A", "B"})
    lab = tuple(item for item in current if item.channel == "lab")
    return online, lab
