import unittest

from nhwatch.analyzer_intake import AnalyzerReading
from nhwatch.calibration_registry import build_registry
from nhwatch.evidence_review import review_diagnosis
from nhwatch.fixtures import blind_batch, complete_batch
from nhwatch.permit_issue import (
    IssueRequest,
    issue_from_request,
    issue_permit,
    issue_snapshot,
    issuance_guard,
    requirement_report,
)
from nhwatch.permit_ledger import PermitLedger
from nhwatch.zero_drift import diagnose_batch


REGISTRY = build_registry({"A": 7, "B": 4, "lab": 3})


def review(rows, batch_id):
    parsed = tuple(AnalyzerReading.parse(row) for row in rows)
    return review_diagnosis(diagnose_batch(parsed, batch_id, REGISTRY), rows=parsed)


class TestPermitIssue(unittest.TestCase):
    def test_complete_review_is_issued(self):
        ledger = PermitLedger()
        result = issue_permit(ledger, review(complete_batch(), "B1"))
        self.assertTrue(result.issued)
        self.assertTrue(result.dispatchable)
        self.assertEqual(issuance_guard(result)["reason"], "issued")
        ledger.close()

    def test_blind_review_does_not_create_dispatchable_permit(self):
        ledger = PermitLedger()
        result = issue_permit(ledger, review(blind_batch(), "B2"))
        self.assertFalse(result.issued)
        self.assertFalse(result.dispatchable)
        self.assertEqual(ledger.permits("B2"), ())
        ledger.close()

    def test_conditional_strategy_issues_active_creditless_permit(self):
        ledger = PermitLedger()
        result = issue_permit(ledger, review(blind_batch(), "B2"), "conditional")
        self.assertTrue(result.issued)
        self.assertTrue(result.dispatchable)
        self.assertEqual(result.permit.mode, "conditional")
        self.assertFalse(result.permit.credit)
        self.assertEqual(result.permit.flow_limit, __import__("decimal").Decimal("600"))
        self.assertEqual(ledger.policy().strategy, "conditional")
        ledger.close()

    def test_strict_hold_persists_reservation_not_permit(self):
        ledger = PermitLedger()
        result = issue_permit(ledger, review(blind_batch(), "B2"), "strict-hold")
        self.assertFalse(result.issued)
        self.assertFalse(result.dispatchable)
        self.assertEqual(result.reason, "held")
        self.assertEqual(ledger.permits("B2"), ())
        reservation = ledger.reservation_for_batch("B2")
        self.assertIsNotNone(reservation)
        self.assertEqual(reservation.mode, "hold")
        self.assertFalse(reservation.active)
        self.assertEqual(reservation.flow_limit, __import__("decimal").Decimal("0"))
        ledger.close()

    def test_stale_rule_request_is_rejected(self):
        ledger = PermitLedger()
        current = ledger.policy()
        request = IssueRequest(
            "B1",
            "strict-hold",
            "operator-7",
            "outlet-release-2025.01",
        )
        with self.assertRaisesRegex(ValueError, "stale-rule-version"):
            issue_from_request(ledger, review(complete_batch(), "B1"), request)
        self.assertEqual(ledger.policy().revision, current.revision)
        ledger.close()

    def test_persisted_permit_can_be_read_back(self):
        ledger = PermitLedger()
        issued = issue_permit(ledger, review(complete_batch(), "B1"))
        snapshot = issue_snapshot(ledger, "B1")
        self.assertTrue(snapshot.issued)
        self.assertEqual(snapshot.permit.permit_id, issued.permit.permit_id)
        ledger.close()

    def test_missing_review_requirements_are_reported(self):
        requirements = requirement_report(review(blind_batch(), "B2"))
        self.assertIn("missing-lab", requirements)
