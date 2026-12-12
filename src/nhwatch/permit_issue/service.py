from __future__ import annotations

from nhwatch.evidence_review import EvidenceReview
from nhwatch.permit_ledger import PermitLedger, StoredPermit, StoredReservation
from nhwatch.release_policy import (
    PolicyError,
    ReleasePermit,
    build_policy,
    derive_release,
    strategy_from,
)

from .contracts import IssueError, IssueRequest, IssueResult


def _stored(permit: ReleasePermit, ledger: PermitLedger) -> StoredPermit:
    return ledger.issue(permit)


def issue_permit(
    ledger: PermitLedger,
    review: EvidenceReview,
    strategy: str | None = None,
) -> IssueResult:
    """Issue release terms for one review under the persisted (or given) strategy.

    A complete review always becomes an active normal permit. A lab gap under
    the conditional strategy becomes an active, credit-less conditional permit;
    any other gap becomes a non-dispatchable hold reservation. The strategy is
    persisted so diagnosis review, issuance and dispatch stay consistent across
    a process restart.
    """
    if review.batch_id != review.batch_id.strip():
        raise IssueError("unstable-batch-id")
    persisted = ledger.policy()
    selected = strategy_from(strategy if strategy is not None else persisted.strategy)
    try:
        identity = ledger.select_policy(selected.value)
    except PolicyError as exc:
        return IssueResult(
            review.batch_id,
            False,
            None,
            str(exc),
            selected.value,
            persisted.rule_version,
        )
    try:
        decision = derive_release(review, build_policy(selected))
    except PolicyError as exc:
        return IssueResult(
            review.batch_id,
            False,
            None,
            str(exc),
            selected.value,
            identity.rule_version,
        )
    if decision.permit is None:
        return IssueResult(
            review.batch_id,
            False,
            None,
            "no-release-terms",
            selected.value,
            identity.rule_version,
        )
    if decision.permit.mode == "normal":
        stored = _stored(decision.permit, ledger)
        return IssueResult(
            review.batch_id,
            True,
            stored,
            "issued",
            selected.value,
            decision.permit.rule_version,
        )
    if decision.permit.mode == "conditional":
        stored = _stored(decision.permit, ledger)
        return IssueResult(
            review.batch_id,
            True,
            stored,
            "conditional-issued",
            selected.value,
            decision.permit.rule_version,
        )
    reservation = ledger.reserve(decision.permit)
    return IssueResult(
        review.batch_id,
        False,
        reservation,
        "held",
        selected.value,
        decision.permit.rule_version,
    )


def issue_from_request(
    ledger: PermitLedger,
    review: EvidenceReview,
    request: IssueRequest,
) -> IssueResult:
    if request.batch_id != review.batch_id:
        raise IssueError("wrong-batch")
    current = ledger.policy()
    if request.expected_rule_version != current.rule_version:
        raise IssueError("stale-rule-version")
    return issue_permit(ledger, review, request.strategy)


def issue_snapshot(ledger: PermitLedger, batch_id: str) -> IssueResult:
    permit = ledger.permit_for_batch(batch_id)
    policy = ledger.policy()
    if permit is None:
        reservation = ledger.reservation_for_batch(batch_id)
        if reservation is None:
            return IssueResult(
                batch_id,
                False,
                None,
                "no-permit",
                policy.strategy,
                policy.rule_version,
            )
        return IssueResult(
            batch_id,
            False,
            reservation,
            "held",
            reservation.strategy,
            reservation.rule_version,
        )
    return IssueResult(
        batch_id,
        True,
        permit,
        "persisted",
        permit.strategy,
        permit.rule_version,
    )


def issuance_guard(result: IssueResult) -> dict[str, object]:
    if result.issued and result.permit is None:
        raise IssueError("issued-without-permit")
    if result.issued and not result.dispatchable:
        raise IssueError("issued-but-not-dispatchable")
    if not result.issued and result.dispatchable:
        raise IssueError("unissued-but-dispatchable")
    if not result.issued and result.reason == "held":
        if result.permit is None or getattr(result.permit, "mode", "") != "hold":
            raise IssueError("hold-without-reservation")
    return {
        "batch_id": result.batch_id,
        "issued": result.issued,
        "dispatchable": result.dispatchable,
        "reason": result.reason,
    }


def requirement_report(review: EvidenceReview) -> tuple[str, ...]:
    missing = []
    if review.status != "complete":
        missing.append(review.reason)
    if review.upper_bound is None:
        missing.append("upper-bound")
    if not review.calibration:
        missing.append("calibration")
    if not review.evidence_digest:
        missing.append("evidence-digest")
    return tuple(sorted(set(missing)))


def can_issue_normal(review: EvidenceReview) -> bool:
    return (
        review.complete
        and review.upper_bound is not None
        and bool(review.calibration)
        and bool(review.evidence_digest)
    )


def can_issue_conditional(review: EvidenceReview) -> bool:
    return (
        review.awaits_lab
        and review.conditional_window
        and review.release_mode == "conditional"
        and review.upper_bound is not None
        and set(review.calibration) == {"A", "B", "lab"}
    )


def permit_reference(result: IssueResult) -> str | None:
    return None if result.permit is None else result.permit.permit_id
