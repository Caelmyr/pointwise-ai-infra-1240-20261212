import unittest

from nhwatch.analyzer_intake import AnalyzerReading
from nhwatch.calibration_registry import build_registry
from nhwatch.evidence_review import review_diagnosis
from nhwatch.fixtures import blind_batch, complete_batch
from nhwatch.release_policy import (
    PolicyError,
    assert_normal_permit,
    build_policy,
    compare_permits,
    derive_release,
    hold_explanation,
    strategy_from,
)
from nhwatch.zero_drift import diagnose_batch


REGISTRY = build_registry({"A": 7, "B": 4, "lab": 3})


def review(rows, batch_id):
    parsed = tuple(AnalyzerReading.parse(row) for row in rows)
    return review_diagnosis(
        diagnose_batch(parsed, batch_id, REGISTRY),
        rows=parsed,
    )


class TestReleasePolicy(unittest.TestCase):
    def test_complete_review_creates_normal_permit(self):
        decision = derive_release(review(complete_batch(), "B1"))
        self.assertTrue(decision.should_issue)
        assert_normal_permit(decision.permit)

    def test_incomplete_review_maps_to_non_dispatchable_hold(self):
        decision = derive_release(review(blind_batch(), "B2"))
        self.assertFalse(decision.should_issue)
        self.assertEqual(decision.permit.mode, "hold")
        self.assertFalse(decision.permit.active)
        self.assertEqual(hold_explanation(decision.permit), "awaiting:missing-lab")

    def test_conditional_strategy_yields_creditless_permit(self):
        decision = derive_release(
            review(blind_batch(), "B2"),
            build_policy("conditional"),
        )
        self.assertTrue(decision.should_issue)
        permit = decision.permit
        self.assertEqual(permit.mode, "conditional")
        self.assertTrue(permit.active)
        self.assertFalse(permit.credit)
        self.assertEqual(permit.flow_limit, __import__("decimal").Decimal("600"))
        self.assertEqual(permit.expected_evidence, "lab:sample")

    def test_conditional_strategy_stays_hold_outside_window(self):
        decision = derive_release(
            review(blind_batch(), "B2"),
            build_policy("strict-hold"),
        )
        self.assertFalse(decision.should_issue)
        self.assertEqual(decision.permit.mode, "hold")

    def test_unknown_strategy_is_rejected(self):
        with self.assertRaises(PolicyError):
            strategy_from("operator-preference")

    def test_permit_comparison_keeps_business_changes_separate(self):
        before = derive_release(review(blind_batch(), "B2")).permit
        after = derive_release(review(blind_batch() + (
            {
                "key": "B2-lab",
                "channel": "lab",
                "batch_id": "B2",
                "kind": "sample",
                "value": "0.20",
                "calibration_revision": 3,
            },
        ), "B2")).permit
        comparison = compare_permits(before, after)
        self.assertTrue(comparison["mode_changed"])
        self.assertTrue(comparison["active_changed"])

    def test_strategy_object_serializes_stably(self):
        payload = build_policy("strict-hold").payload()
        self.assertEqual(payload["strategy"], "strict-hold")
        self.assertEqual(payload["normal_flow"], "1000")
