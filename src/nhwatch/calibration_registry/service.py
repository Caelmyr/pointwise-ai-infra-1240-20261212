from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Iterable, Mapping

from .contracts import (
    CalibrationBinding,
    CalibrationError,
    CalibrationIssue,
    CalibrationRegistry,
)


def build_registry(
    values: Mapping[str, int] | Iterable[CalibrationBinding],
    zero_spans: Mapping[str, Decimal] | None = None,
) -> CalibrationRegistry:
    if isinstance(values, Mapping):
        spans = zero_spans or {}
        bindings = tuple(
            CalibrationBinding(
                str(channel),
                int(revision),
                Decimal(str(spans.get(channel, "2.0"))),
            )
            for channel, revision in values.items()
        )
    else:
        bindings = tuple(values)
    if not bindings:
        raise CalibrationError("empty-registry")
    return CalibrationRegistry(bindings)


def stale_channels(
    registry: CalibrationRegistry,
    observed: Mapping[str, int],
) -> tuple[str, ...]:
    return tuple(sorted(
        channel
        for channel, revision in observed.items()
        if not registry.accepts(channel, revision)
    ))


def audit_bindings(
    registry: CalibrationRegistry,
    observed: Iterable[tuple[str, int]],
) -> tuple[CalibrationIssue, ...]:
    issues = []
    for channel, revision in sorted(set(observed)):
        try:
            registry.ensure_revision(channel, revision)
        except CalibrationError as exc:
            reason = str(exc).split(":", 1)[0]
            issues.append(CalibrationIssue(channel, int(revision), reason))
    return tuple(issues)


def upgrade_registry(
    registry: CalibrationRegistry,
    upgrades: Mapping[str, int],
) -> CalibrationRegistry:
    """Return a new immutable catalog and reject attempts to move a channel backward."""
    current = {item.channel: item for item in registry.bindings}
    for channel, revision in upgrades.items():
        if channel not in current:
            raise CalibrationError(f"unknown-channel:{channel}")
        if int(revision) <= current[channel].revision:
            raise CalibrationError("revision-not-increasing")
        old = current[channel]
        current[channel] = CalibrationBinding(
            channel,
            int(revision),
            old.zero_span,
            "2026-12-12",
            "operator-approved",
        )
    return CalibrationRegistry(tuple(current.values()))


def zero_span_checks(
    registry: CalibrationRegistry,
    zero_values: Mapping[str, Decimal],
) -> tuple[dict[str, str], ...]:
    checks = []
    for channel, value in sorted(zero_values.items()):
        span = registry.zero_span(channel)
        state = "in-range" if Decimal(0) <= value <= span else "outside-calibration-span"
        checks.append({
            "channel": channel,
            "value": format(value, "f"),
            "span": format(span, "f"),
            "state": state,
        })
    return tuple(checks)


def group_observed_revisions(
    rows: Iterable[tuple[str, int]],
) -> dict[int, tuple[str, ...]]:
    grouped: dict[int, list[str]] = defaultdict(list)
    for channel, revision in rows:
        grouped[int(revision)].append(channel)
    return {
        revision: tuple(sorted(set(channels)))
        for revision, channels in sorted(grouped.items())
    }


def require_lab_binding(registry: CalibrationRegistry) -> CalibrationBinding:
    try:
        return registry.binding("lab")
    except CalibrationError as exc:
        raise CalibrationError("lab-calibration-missing") from exc
