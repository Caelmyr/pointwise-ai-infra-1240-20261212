from __future__ import annotations

from decimal import Decimal

from nhwatch.evidence_review import EvidenceReview, validate_review

from .contracts import (
    PolicyError,
    ReleaseDecision,
    ReleasePermit,
    ReleasePolicy,
    ReleaseStrategy,
)


def strategy_from(raw: str | ReleaseStrategy) -> ReleaseStrategy:
    if isinstance(raw, ReleaseStrategy):
        return raw
    try:
        return ReleaseStrategy(str(raw).strip().lower())
    except ValueError as exc:
        raise PolicyError(f"unknown-strategy:{raw}") from exc


def build_policy(
    strategy: str | ReleaseStrategy = ReleaseStrategy.STRICT_HOLD,
    normal_flow: Decimal | str = Decimal("1000"),
    conditional_flow: Decimal | str = Decimal("600"),
) -> ReleasePolicy:
    return ReleasePolicy(
        strategy_from(strategy),
        Decimal(str(normal_flow)),
        Decimal(str(conditional_flow)),
    )


def _normal_permit(
    review: EvidenceReview,
    policy: ReleasePolicy,
) -> ReleasePermit:
    return ReleasePermit(
        review.batch_id,
        "normal",
        True,
        review.upper_bound,
        policy.normal_flow,
        True,
        review.evidence_digest,
        review.calibration,
        policy.strategy.value,
        policy.rule_version,
        "complete-evidence",
    )


def _conditional_permit(
    review: EvidenceReview,
    policy: ReleasePolicy,
) -> ReleasePermit:
    return ReleasePermit(
        review.batch_id,
        "conditional",
        True,
        review.upper_bound,
        policy.conditional_flow,
        False,
        review.evidence_digest,
        review.calibration,
        policy.strategy.value,
        policy.rule_version,
        "awaiting-lab-conditional",
        expected_evidence="lab:sample",
        pending=True,
    )


def _hold_permit(
    review: EvidenceReview,
    policy: ReleasePolicy,
) -> ReleasePermit:
    return ReleasePermit(
        review.batch_id,
        "hold",
        False,
        review.upper_bound,
        Decimal(0),
        False,
        review.evidence_digest,
        review.calibration,
        policy.strategy.value,
        policy.rule_version,
        review.reason,
        expected_evidence="lab:sample" if review.awaits_lab else "",
        pending=True,
    )


def derive_release(
    review: EvidenceReview,
    policy: ReleasePolicy | None = None,
) -> ReleaseDecision:
    """Derive release terms for the selected strategy from one shared review.

    Complete evidence always yields a normal permit. A lab gap yields either an
    active conditional permit (explicit ``conditional`` strategy, inside the
    conditional window) or a non-dispatchable hold reservation. The strategy
    never changes the zero-water corrected values, batch identity or calibration
    binding; it only changes the release terms derived from the same review.
    """
    validate_review(review)
    selected = policy or build_policy()
    if review.complete:
        return ReleaseDecision(True, _normal_permit(review, selected), "normal-release")
    if (
        selected.strategy is ReleaseStrategy.CONDITIONAL
        and review.awaits_lab
        and review.conditional_window
        and review.upper_bound is not None
    ):
        return ReleaseDecision(
            True,
            _conditional_permit(review, selected),
            "conditional-release",
        )
    return ReleaseDecision(False, _hold_permit(review, selected), "strict-hold")


def assert_conditional_permit(permit: ReleasePermit) -> None:
    if permit.mode != "conditional" or not permit.active:
        raise PolicyError("permit-not-conditional")
    if permit.credit:
        raise PolicyError("conditional-permit-with-credit")
    if permit.upper_bound is None:
        raise PolicyError("conditional-permit-without-bound")
    if permit.flow_limit <= 0:
        raise PolicyError("conditional-permit-without-flow")
    if not permit.evidence_digest or set(permit.calibration) != {"A", "B", "lab"}:
        raise PolicyError("conditional-permit-without-evidence")
    if permit.expected_evidence != "lab:sample":
        raise PolicyError("conditional-permit-without-obligation")


def assert_normal_permit(permit: ReleasePermit) -> None:
    if permit.mode != "normal" or not permit.active:
        raise PolicyError("permit-not-normal")
    if permit.upper_bound is None:
        raise PolicyError("normal-permit-without-bound")
    if permit.flow_limit <= 0:
        raise PolicyError("normal-permit-without-flow")
    if not permit.credit:
        raise PolicyError("normal-permit-without-credit")
    if not permit.evidence_digest or not permit.calibration:
        raise PolicyError("normal-permit-without-evidence")


def permit_binding(permit: ReleasePermit) -> tuple[object, ...]:
    return (
        permit.batch_id,
        permit.mode,
        permit.active,
        permit.evidence_digest,
        tuple(sorted(permit.calibration.items())),
        permit.strategy,
        permit.rule_version,
    )


def compare_permits(
    left: ReleasePermit,
    right: ReleasePermit,
) -> dict[str, object]:
    if left.batch_id != right.batch_id:
        raise PolicyError("batch-mismatch")
    return {
        "batch_id": left.batch_id,
        "mode_changed": left.mode != right.mode,
        "active_changed": left.active != right.active,
        "flow_changed": left.flow_limit != right.flow_limit,
        "credit_changed": left.credit != right.credit,
        "evidence_changed": left.evidence_digest != right.evidence_digest,
    }


def hold_explanation(permit: ReleasePermit) -> str:
    if permit.mode != "hold" or permit.active:
        raise PolicyError("not-a-hold-term")
    return f"awaiting:{permit.reason}"


def normal_explanation(permit: ReleasePermit) -> str:
    assert_normal_permit(permit)
    return (
        f"release:{permit.batch_id}:"
        f"{permit.flow_limit.normalize()}m3/h:credit"
    )
