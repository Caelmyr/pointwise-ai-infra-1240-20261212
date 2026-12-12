from __future__ import annotations

from decimal import Decimal

from nhwatch.permit_ledger import PermitLedger, StoreError

from .contracts import DispatchError, DispatchRequest, DispatchResult


def validate_request(request: DispatchRequest) -> None:
    if request.requested_flow <= 0:
        raise DispatchError("invalid-flow")
    if request.declared_mode not in {"normal", "conditional"}:
        raise DispatchError("invalid-mode")
    if request.calibration_revision < 1:
        raise DispatchError("invalid-calibration")
    if not request.calibration:
        raise DispatchError("missing-calibration-binding")


def release_outlet(
    ledger: PermitLedger,
    request: DispatchRequest,
) -> DispatchResult:
    try:
        validate_request(request)
        permit = ledger.permit(request.permit_id)
        if permit.mode != "normal":
            raise DispatchError("normal-permit-required")
        if permit.calibration != request.calibration:
            raise DispatchError("calibration-binding-mismatch")
        receipt = ledger.consume(
            request.permit_id,
            request.batch_id,
            request.calibration_revision,
            request.requested_flow,
            request.declared_mode,
            request.evidence_digest,
        )
    except (DispatchError, StoreError, ValueError) as exc:
        reason = str(exc) or "dispatch-rejected"
        return DispatchResult(False, reason, None, Decimal(0))
    return DispatchResult(True, "released", receipt, receipt.accepted_flow)


def issue_flow_range(ledger: PermitLedger, permit_id: str) -> dict[str, str]:
    permit = ledger.permit(permit_id)
    return {
        "mode": permit.mode,
        "minimum": "0",
        "maximum": format(permit.flow_limit, "f"),
        "active": str(permit.active).lower(),
    }


def receipt_snapshot(ledger: PermitLedger, batch_id: str) -> tuple[dict, ...]:
    return tuple(item.payload() for item in ledger.receipts(batch_id))


def dispatch_preflight(
    ledger: PermitLedger,
    request: DispatchRequest,
) -> dict[str, object]:
    try:
        validate_request(request)
        permit = ledger.permit(request.permit_id)
    except (DispatchError, StoreError, ValueError) as exc:
        return {"ready": False, "reason": str(exc)}
    reasons = []
    if permit.batch_id != request.batch_id:
        reasons.append("wrong-batch")
    if not permit.active:
        reasons.append("inactive-permit")
    if permit.mode != "normal":
        reasons.append("normal-permit-required")
    if permit.calibration != request.calibration:
        reasons.append("calibration-binding-mismatch")
    if request.requested_flow > permit.flow_limit:
        reasons.append("flow-exceeds-permit")
    return {
        "ready": not reasons,
        "reason": "ready" if not reasons else reasons[0],
        "permit_id": permit.permit_id,
        "maximum": format(permit.flow_limit, "f"),
    }
