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
from nhwatch.release_policy import build_policy
from nhwatch.zero_drift import diagnose_batch, zero_water_stability

from .fixtures import blind_batch, complete_batch, demo_readings, lab_completion


class Workbench:
    def __init__(self, db: str = ":memory:"):
        self.ledger = PermitLedger(db)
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
        return review_diagnosis(self.diagnose(batch_id), rows=rows)

    def issue(self, batch_id: str, strategy: str = "strict-hold"):
        return issue_permit(self.ledger, self.review(batch_id), strategy)

    def issue_snapshot(self, batch_id: str):
        return issue_snapshot(self.ledger, batch_id)

    def dispatch(self, payload: dict):
        return release_outlet(self.ledger, DispatchRequest.parse(payload))

    def permits(self, batch_id: str | None = None):
        return self.ledger.permits(batch_id)

    def receipts(self, batch_id: str | None = None):
        return self.ledger.receipts(batch_id)

    def policy(self):
        persisted = self.ledger.policy()
        terms = build_policy(persisted.strategy, conditional_flow="600")
        return {
            **persisted.payload(),
            "terms": terms.payload(),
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
        receipts = [item.payload() for item in self.receipts(batch_id)]
        stability = zero_water_stability(diagnosis, self.registry)
        return {
            "batch_id": batch_id,
            "diagnosis": diagnosis.payload(),
            "review": review.payload(),
            "zero_stability": list(stability),
            "permits": permits,
            "receipts": receipts,
            "policy": self.policy(),
        }


def demo_payload(workbench: Workbench) -> dict[str, object]:
    ingested = workbench.ingest(demo_readings())
    b1 = workbench.diagnose("B1")
    b2 = workbench.diagnose("B2")
    first_issue = workbench.issue("B1", "strict-hold")
    held = workbench.issue("B2", "strict-hold")
    permit = first_issue.permit
    release = None
    if permit is not None:
        request = {
            "permit_id": permit.permit_id,
            "batch_id": "B1",
            "calibration_revision": 7,
            "declared_mode": "normal",
            "requested_flow": "850",
            "evidence_digest": permit.evidence_digest,
            "calibration": permit.calibration,
        }
        release = workbench.dispatch(request).payload()
    return {
        "ingest": ingested,
        "diagnoses": {
            "B1": b1.payload(),
            "B2": b2.payload(),
        },
        "issues": {
            "B1": first_issue.payload(),
            "B2": held.payload(),
        },
        "release": release,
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
