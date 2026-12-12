from __future__ import annotations

from decimal import Decimal
from typing import Iterable

from nhwatch.analyzer_intake import (
    AnalyzerReading,
    current_readings,
    normalize_readings,
)
from nhwatch.calibration_registry import build_registry
from nhwatch.evidence_review import compare_reviews, review_diagnosis
from nhwatch.outlet_dispatch import DispatchRequest, release_outlet
from nhwatch.permit_issue import issue_permit, issue_snapshot
from nhwatch.permit_ledger import PermitLedger
from nhwatch.release_policy import (
    ReleaseStrategy,
    build_policy,
    strategy_from,
)
from nhwatch.zero_drift import diagnose_batch, zero_water_stability

from .fixtures import blind_batch, complete_batch, demo_readings, lab_completion


class Workbench:
    def __init__(self, db: str = ":memory:", strategy: str | None = None):
        self.ledger = PermitLedger(db)
        if strategy is not None:
            selected = strategy_from(strategy)
            self.ledger.select_policy(selected.value)
        self.registry = build_registry(
            {"A": 7, "B": 4, "lab": 3},
            {
                "A": Decimal("2.0"),
                "B": Decimal("2.0"),
                "lab": Decimal("2.0"),
            },
        )

    def close(self) -> None:
        self.ledger.close()

    def __enter__(self) -> "Workbench":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    @property
    def strategy(self) -> str:
        return self.ledger.policy().strategy

    def select_strategy(self, strategy: str) -> dict[str, object]:
        selected = strategy_from(strategy)
        persisted = self.ledger.select_policy(selected.value)
        return {
            **persisted.payload(),
            "terms": build_policy(persisted.strategy, conditional_flow="600").payload(),
        }

    def ingest(self, rows: Iterable[dict | AnalyzerReading]) -> dict[str, object]:
        result = normalize_readings(rows, self.ledger.readings())
        self.ledger.save_readings(result.inserted)
        return result.payload()

    def readings(self) -> tuple[AnalyzerReading, ...]:
        return current_readings(self.ledger.readings())

    def diagnose(self, batch_id: str):
        return diagnose_batch(self.readings(), batch_id, self.registry)

    def review(self, batch_id: str):
        rows = tuple(item for item in self.readings() if item.batch_id == batch_id)
        return review_diagnosis(
            self.diagnose(batch_id),
            rows=rows,
            strategy=self.strategy,
        )

    def issue(self, batch_id: str, strategy: str | None = None):
        """Select (and persist) the strategy, then issue from a matching review."""
        if strategy is not None:
            self.select_strategy(strategy)
        return issue_permit(self.ledger, self.review(batch_id))

    def issue_snapshot(self, batch_id: str):
        return issue_snapshot(self.ledger, batch_id)

    def dispatch(self, payload: dict):
        return release_outlet(self.ledger, DispatchRequest.parse(payload))

    def permits(self, batch_id: str | None = None):
        return self.ledger.permits(batch_id)

    def reservations(self, batch_id: str | None = None):
        return self.ledger.reservations(batch_id)

    def receipts(self, batch_id: str | None = None):
        return self.ledger.receipts(batch_id)

    def policy(self):
        persisted = self.ledger.policy()
        terms = build_policy(persisted.strategy, conditional_flow="600")
        return {
            **persisted.payload(),
            "terms": terms.payload(),
            "mode": (
                "normal+conditional"
                if persisted.strategy == ReleaseStrategy.CONDITIONAL.value
                else "normal+hold"
            ),
        }

    def diagnose_many(self, batch_ids: Iterable[str]) -> dict[str, object]:
        return {
            batch_id: {
                "diagnosis": self.diagnose(batch_id).payload(),
                "review": self.review(batch_id).payload(),
            }
            for batch_id in sorted(set(batch_ids))
        }

    def snapshot(self, batch_id: str) -> dict[str, object]:
        diagnosis = self.diagnose(batch_id)
        review = self.review(batch_id)
        permits = [item.payload() for item in self.permits(batch_id)]
        reservations = [item.payload() for item in self.reservations(batch_id)]
        receipts = [item.payload() for item in self.receipts(batch_id)]
        stability = zero_water_stability(diagnosis, self.registry)
        return {
            "batch_id": batch_id,
            "diagnosis": diagnosis.payload(),
            "review": review.payload(),
            "zero_stability": list(stability),
            "permits": permits,
            "reservations": reservations,
            "receipts": receipts,
            "policy": self.policy(),
        }


def release_request(permit, batch_id: str, flow: str) -> dict[str, object]:
    return {
        "permit_id": permit.permit_id,
        "batch_id": batch_id,
        "calibration_revision": permit.calibration["A"],
        "declared_mode": permit.mode,
        "requested_flow": flow,
        "evidence_digest": permit.evidence_digest,
        "calibration": permit.calibration,
    }


def demo_payload(workbench: Workbench) -> dict[str, object]:
    """Run the shared case under the workbench's persisted strategy.

    B1 has complete evidence and always releases normally. B2 lacks the lab
    sample: under ``conditional`` it releases once at the 600 m3/h conditional
    cap without full credit, under ``strict-hold`` it produces a non-executable
    hold reservation and the outlet rejects it. After the lab value arrives, a
    new normal permit can release B2 at 1000 m3/h in both strategies.
    """
    strategy = workbench.strategy
    ingested = workbench.ingest(demo_readings())
    b1 = workbench.diagnose("B1")
    b2 = workbench.diagnose("B2")
    b1_review_before = workbench.review("B1")
    b2_review_before = workbench.review("B2")
    b1_issue = workbench.issue("B1")
    b2_issue = workbench.issue("B2")

    releases: dict[str, object] = {}
    if b1_issue.permit is not None:
        releases["B1"] = workbench.dispatch(
            release_request(b1_issue.permit, "B1", "850")
        ).payload()
    if b2_issue.permit is not None:
        releases["B2_before_lab"] = workbench.dispatch(
            release_request(b2_issue.permit, "B2", "600")
        ).payload()
        if strategy == ReleaseStrategy.CONDITIONAL.value:
            releases["B2_before_lab_over_cap"] = workbench.dispatch(
                release_request(b2_issue.permit, "B2", "900")
            ).payload()
    else:
        reservation = workbench.ledger.reservation_for_batch("B2")
        if reservation is not None:
            releases["B2_before_lab"] = workbench.dispatch(
                {
                    "permit_id": reservation.reservation_id,
                    "batch_id": "B2",
                    "calibration_revision": reservation.calibration["A"],
                    "declared_mode": "hold",
                    "requested_flow": "600",
                    "evidence_digest": reservation.evidence_digest,
                    "calibration": reservation.calibration,
                }
            ).payload()

    # Lab evidence arrives; B2 must earn a fresh normal permit in both strategies.
    workbench.ingest(lab_completion("B2"))
    b2_after = workbench.diagnose("B2")
    b2_review_after = workbench.review("B2")
    b2_normal_issue = workbench.issue("B2")
    releases["B2_after_lab"] = (
        None
        if b2_normal_issue.permit is None
        else workbench.dispatch(
            release_request(b2_normal_issue.permit, "B2", "1000")
        ).payload()
    )
    return {
        "strategy": strategy,
        "ingest": ingested,
        "diagnoses": {
            "B1": b1.payload(),
            "B2_before_lab": b2.payload(),
            "B2_after_lab": b2_after.payload(),
        },
        "reviews": {
            "B1": b1_review_before.payload(),
            "B2_before_lab": b2_review_before.payload(),
            "B2_after_lab": b2_review_after.payload(),
        },
        "issues": {
            "B1": b1_issue.payload(),
            "B2_before_lab": b2_issue.payload(),
            "B2_after_lab": b2_normal_issue.payload(),
        },
        "releases": releases,
        "reservations": [
            item.payload() for item in workbench.reservations("B2")
        ],
        "receipts": {
            batch: [item.payload() for item in workbench.receipts(batch)]
            for batch in ("B1", "B2")
        },
        "policy": workbench.policy(),
    }


def completion_preview(workbench: Workbench) -> dict[str, object]:
    before = workbench.review("B2")
    workbench.ingest(lab_completion("B2"))
    after = workbench.review("B2")
    return compare_reviews(before, after)


def seed_batches(workbench: Workbench) -> dict[str, object]:
    complete = workbench.ingest(complete_batch("S1"))
    blind = workbench.ingest(blind_batch("S2"))
    return {"complete": complete, "blind": blind}
