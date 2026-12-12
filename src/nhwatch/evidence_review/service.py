from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from nhwatch.analyzer_intake import AnalyzerReading, evidence_fingerprint
from nhwatch.zero_drift import BatchDiagnosis

from .contracts import EvidenceReview, ReviewDecision, ReviewError, ReviewWindow


def _upper_bound(
    values: Iterable[Decimal],
    window: ReviewWindow,
) -> Decimal | None:
    candidates = list(values)
    if not candidates:
        return None
    return max(candidates) + window.margin


def review_diagnosis(
    diagnosis: BatchDiagnosis,
    window: ReviewWindow = ReviewWindow(),
    rows: Iterable[AnalyzerReading] = (),
    strategy: str = "strict-hold",
) -> EvidenceReview:
    materialized = tuple(rows)
    digest = evidence_fingerprint(materialized) if materialized else diagnosis.evidence_digest
    upper = _upper_bound(diagnosis.channel_values.values(), window)
    conditional = (
        diagnosis.state == "blind"
        and diagnosis.reason == "missing-lab"
        and upper is not None
        and upper <= window.conditional_ceiling
    )
    if diagnosis.state == "normal":
        status = "complete"
    elif diagnosis.reason == "missing-lab":
        status = "awaiting-lab"
    elif diagnosis.state == "inconsistent":
        status = "rejected"
    else:
        status = "incomplete"
    selected = str(strategy).strip().lower()
    if status == "complete":
        release_mode = "normal"
    elif selected == "conditional" and conditional:
        release_mode = "conditional"
    else:
        release_mode = "hold"
    return EvidenceReview(
        diagnosis.batch_id,
        status,
        diagnosis.reason,
        diagnosis.channel_values,
        diagnosis.lab_value,
        diagnosis.balanced_value,
        upper,
        conditional,
        diagnosis.calibration,
        digest,
        diagnosis.policy_version,
        window.version,
        diagnosis.isolated,
        strategy=selected,
        release_mode=release_mode,
        zero_states=diagnosis.zero_states,
        zero_variance=diagnosis.zero_variance,
    )


def validate_review(review: EvidenceReview) -> None:
    if not review.batch_id:
        raise ReviewError("missing-batch")
    if review.status not in {"complete", "awaiting-lab", "rejected", "incomplete"}:
        raise ReviewError("unknown-review-status")
    if review.status in {"complete", "awaiting-lab"} and review.upper_bound is None:
        raise ReviewError("missing-upper-bound")
    if review.complete and review.lab_value is None:
        raise ReviewError("complete-review-without-lab")
    if review.conditional_window and not review.awaits_lab:
        raise ReviewError("conditional-window-outside-lab-gap")


def decide_review(review: EvidenceReview) -> ReviewDecision:
    validate_review(review)
    allowed = review.complete
    reason = "complete-evidence" if allowed else review.reason
    return ReviewDecision(allowed, reason, review.batch_id, review.digest())


def bound_checks(review: EvidenceReview) -> dict[str, object]:
    if review.upper_bound is None:
        return {
            "available": False,
            "conditional_window": False,
            "reason": review.reason,
        }
    return {
        "available": True,
        "upper_bound": format(review.upper_bound, "f"),
        "conditional_window": review.conditional_window,
        "complete": review.complete,
    }


def evidence_gaps(review: EvidenceReview) -> tuple[str, ...]:
    gaps = []
    if review.lab_value is None:
        gaps.append("lab-sample")
    for channel in ("A", "B"):
        if channel not in review.corrected_values:
            gaps.append(f"{channel}-corrected-value")
    for item in review.isolated:
        gaps.append(f"{item['channel']}:{item['reason']}")
    return tuple(sorted(gaps))


def compare_reviews(
    before: EvidenceReview,
    after: EvidenceReview,
) -> dict[str, object]:
    if before.batch_id != after.batch_id:
        raise ReviewError("batch-mismatch")
    return {
        "batch_id": before.batch_id,
        "status_before": before.status,
        "status_after": after.status,
        "upper_before": (
            None if before.upper_bound is None else format(before.upper_bound, "f")
        ),
        "upper_after": (
            None if after.upper_bound is None else format(after.upper_bound, "f")
        ),
        "evidence_changed": before.evidence_digest != after.evidence_digest,
    }
