import unittest
from decimal import Decimal

from nhwatch.analyzer_intake import AnalyzerReading
from nhwatch.calibration_registry import build_registry
from nhwatch.evidence_review import (
    ReviewError,
    compare_reviews,
    decide_review,
    evidence_gaps,
    review_diagnosis,
    validate_review,
)
from nhwatch.fixtures import blind_batch, complete_batch, lab_completion
from nhwatch.zero_drift import diagnose_batch


REGISTRY = build_registry({"A": 7, "B": 4, "lab": 3})


def diagnose(rows, batch):
    parsed = tuple(AnalyzerReading.parse(row) for row in rows)
    return diagnose_batch(parsed, batch, REGISTRY), parsed


class TestEvidenceReview(unittest.TestCase):
    def test_complete_evidence_is_decidable(self):
        diagnosis, rows = diagnose(complete_batch(), "B1")
        review = review_diagnosis(diagnosis, rows=rows)
        self.assertEqual(review.status, "complete")
        self.assertTrue(decide_review(review).allowed)

    def test_blind_batch_has_conservative_window(self):
        diagnosis, rows = diagnose(blind_batch(), "B2")
        review = review_diagnosis(diagnosis, rows=rows)
        self.assertEqual(review.status, "awaiting-lab")
        self.assertTrue(review.conditional_window)
        self.assertEqual(review.upper_bound, Decimal("0.22"))

    def test_lab_gap_is_reported_without_reading_consumption(self):
        diagnosis, rows = diagnose(blind_batch(), "B2")
        review = review_diagnosis(diagnosis, rows=rows)
        self.assertIn("lab-sample", evidence_gaps(review))
        self.assertFalse(decide_review(review).allowed)

    def test_review_rejects_complete_without_lab(self):
        diagnosis, rows = diagnose(blind_batch(), "B2")
        review = review_diagnosis(diagnosis, rows=rows)
        broken = review.__class__(
            **{**review.__dict__, "status": "complete"}
        )
        with self.assertRaises(ReviewError):
            validate_review(broken)

    def test_lab_completion_changes_review_state(self):
        before_diag, before_rows = diagnose(blind_batch(), "B2")
        before = review_diagnosis(before_diag, rows=before_rows)
        after_diag, after_rows = diagnose(blind_batch() + lab_completion(), "B2")
        after = review_diagnosis(after_diag, rows=after_rows)
        comparison = compare_reviews(before, after)
        self.assertTrue(comparison["evidence_changed"])
        self.assertEqual(comparison["status_after"], "complete")

    def test_review_digest_is_stable(self):
        diagnosis, rows = diagnose(complete_batch(), "B1")
        first = review_diagnosis(diagnosis, rows=rows)
        second = review_diagnosis(diagnosis, rows=reversed(rows))
        self.assertEqual(first.digest(), second.digest())
