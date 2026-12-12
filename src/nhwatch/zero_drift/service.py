from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from nhwatch.analyzer_intake import (
    AnalyzerReading,
    channel_index,
    current_readings,
    evidence_fingerprint,
)
from nhwatch.calibration_registry import CalibrationRegistry

from .contracts import BatchDiagnosis, ChannelCorrection, DriftPolicy


def corrections_for(
    rows: Iterable[AnalyzerReading],
    registry: CalibrationRegistry,
) -> tuple[tuple[ChannelCorrection, ...], tuple[dict[str, str], ...]]:
    index = channel_index(current_readings(rows))
    corrections = []
    isolated = []
    for channel in ("A", "B"):
        pair = index.get(channel, {})
        sample = pair.get("sample")
        zero = pair.get("zero")
        if sample is None or zero is None:
            continue
        for reading in (sample, zero):
            if not registry.accepts(channel, reading.calibration_revision):
                isolated.append({
                    "channel": channel,
                    "reason": "stale-calibration",
                    "revision": str(reading.calibration_revision),
                })
                break
        else:
            corrections.append(ChannelCorrection(
                channel,
                sample.value,
                zero.value,
                sample.value - zero.value,
                sample.calibration_revision,
            ))
    return tuple(corrections), tuple(isolated)


def _lab_value(
    rows: Iterable[AnalyzerReading],
    registry: CalibrationRegistry,
) -> tuple[Decimal | None, tuple[dict[str, str], ...]]:
    index = channel_index(current_readings(rows))
    reading = index.get("lab", {}).get("sample")
    if reading is None:
        return None, ()
    if not registry.accepts("lab", reading.calibration_revision):
        return None, ({
            "channel": "lab",
            "reason": "stale-calibration",
            "revision": str(reading.calibration_revision),
        },)
    return reading.value, ()


def balanced_value(
    corrections: Iterable[ChannelCorrection],
    lab_value: Decimal | None,
) -> Decimal:
    values = [item.corrected for item in corrections]
    if lab_value is not None:
        values.append(lab_value)
    if not values:
        raise ValueError("no-valid-evidence")
    return sum(values, Decimal(0)) / Decimal(len(values))


def diagnose_batch(
    readings: Iterable[AnalyzerReading],
    batch_id: str,
    registry: CalibrationRegistry,
    policy: DriftPolicy = DriftPolicy(),
) -> BatchDiagnosis:
    all_current = current_readings(readings)
    rows = tuple(item for item in all_current if item.batch_id == batch_id)
    digest = evidence_fingerprint(rows)
    if not rows:
        return BatchDiagnosis(
            batch_id,
            {},
            {},
            None,
            "blind",
            "missing-batch-evidence",
            registry.map(),
            digest,
            None,
            policy_version=policy.version,
        )

    corrections, stale = corrections_for(rows, registry)
    lab, lab_stale = _lab_value(rows, registry)
    isolated = stale + lab_stale
    values = {item.channel: item.corrected for item in corrections}
    zeros = {item.channel: item.zero for item in corrections}
    common = (batch_id, values, zeros, lab)
    if len(values) != 2:
        return BatchDiagnosis(
            *common,
            "blind",
            "missing-channel",
            registry.map(),
            digest,
            balanced_value(corrections, lab) if corrections else None,
            isolated=isolated,
            policy_version=policy.version,
        )
    if abs(values["A"] - values["B"]) > policy.consistency_limit:
        return BatchDiagnosis(
            *common,
            "inconsistent",
            "channels-disagree",
            registry.map(),
            digest,
            balanced_value(corrections, lab),
            isolated=isolated,
            policy_version=policy.version,
        )
    if lab is None:
        return BatchDiagnosis(
            *common,
            "blind",
            "missing-lab",
            registry.map(),
            digest,
            balanced_value(corrections, None),
            isolated=isolated,
            policy_version=policy.version,
        )
    paired_change = (values["A"] + values["B"]) / Decimal(2)
    if abs(paired_change - lab) > policy.agreement_limit:
        return BatchDiagnosis(
            *common,
            "inconsistent",
            "lab-disagrees",
            registry.map(),
            digest,
            balanced_value(corrections, lab),
            isolated=isolated,
            policy_version=policy.version,
        )
    return BatchDiagnosis(
        *common,
        "normal",
        "paired-zero-stable",
        registry.map(),
        digest,
        balanced_value(corrections, lab),
        isolated=isolated,
        policy_version=policy.version,
    )


def zero_common_shift(
    readings: Iterable[AnalyzerReading],
    offset: Decimal,
) -> tuple[AnalyzerReading, ...]:
    shifted = []
    for item in readings:
        shifted.append(AnalyzerReading(
            item.key,
            item.channel,
            item.batch_id,
            item.kind,
            item.value + offset,
            item.calibration_revision,
            item.evidence_revision,
            item.unit,
            item.source,
        ))
    return tuple(shifted)


def channel_spread(diagnosis: BatchDiagnosis) -> Decimal | None:
    if "A" not in diagnosis.channel_values or "B" not in diagnosis.channel_values:
        return None
    return abs(diagnosis.channel_values["A"] - diagnosis.channel_values["B"])


def zero_water_stability(
    diagnosis: BatchDiagnosis,
    registry: CalibrationRegistry,
) -> tuple[dict[str, str], ...]:
    results = []
    for channel, value in sorted(diagnosis.zero_values.items()):
        span = registry.zero_span(channel)
        state = "stable" if value <= span else "outside-span"
        results.append({
            "channel": channel,
            "zero": format(value, "f"),
            "span": format(span, "f"),
            "state": state,
        })
    return tuple(results)
