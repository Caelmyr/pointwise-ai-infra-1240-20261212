"""End-to-end tests for the persisted release strategy.

The same initial evidence (B1 complete, B2 missing lab) must produce either a
600 m3/h credit-less conditional release or a zero-flow hold reservation, and
both must converge on a fresh 1000 m3/h normal release after the lab sample
arrives. Diagnosis, issuance and outlet execution share one persisted choice.
"""

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from nhwatch.fixtures import blind_batch, complete_batch, demo_readings, lab_completion
from nhwatch.http_api import handle_api
from nhwatch.workbench import Workbench, demo_payload


def dispatch_request(permit, batch_id, flow):
    return {
        "permit_id": permit.permit_id,
        "batch_id": batch_id,
        "calibration_revision": permit.calibration["A"],
        "declared_mode": permit.mode,
        "requested_flow": flow,
        "evidence_digest": permit.evidence_digest,
        "calibration": permit.calibration,
    }


class ConditionalStrategyTests(unittest.TestCase):
    def setUp(self):
        self.workbench = Workbench(strategy="conditional")
        self.workbench.ingest(demo_readings())

    def tearDown(self):
        self.workbench.close()

    def test_review_announces_conditional_mode(self):
        review = self.workbench.review("B2")
        self.assertEqual(review.release_mode, "conditional")
        self.assertEqual(review.strategy, "conditional")
        self.assertTrue(review.conditional_window)
        self.assertEqual(review.upper_bound, Decimal("0.22"))

    def test_conditional_permit_releases_at_600_without_credit(self):
        issued = self.workbench.issue("B2")
        self.assertTrue(issued.issued)
        self.assertTrue(issued.dispatchable)
        permit = issued.permit
        self.assertEqual(permit.mode, "conditional")
        self.assertTrue(permit.active)
        self.assertFalse(permit.credit)
        self.assertEqual(permit.flow_limit, Decimal("600"))
        self.assertEqual(permit.expected_evidence, "lab:sample")

        result = self.workbench.dispatch(dispatch_request(permit, "B2", "600"))
        self.assertTrue(result.accepted)
        self.assertEqual(result.accepted_flow, Decimal("600"))
        self.assertEqual(result.receipt.declared_mode, "conditional")
        self.assertFalse(result.receipt.credit)

    def test_conditional_permit_cannot_exceed_600(self):
        permit = self.workbench.issue("B2").permit
        result = self.workbench.dispatch(dispatch_request(permit, "B2", "601"))
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "flow-exceeds-permit")
        self.assertEqual(self.workbench.receipts("B2"), ())

    def test_conditional_cannot_be_declared_normal(self):
        permit = self.workbench.issue("B2").permit
        raw = dispatch_request(permit, "B2", "600")
        raw["declared_mode"] = "normal"
        result = self.workbench.dispatch(raw)
        self.assertEqual(result.reason, "mode-mismatch")
        self.assertEqual(self.workbench.receipts("B2"), ())

    def test_conditional_permit_produces_one_receipt(self):
        permit = self.workbench.issue("B2").permit
        first = self.workbench.dispatch(dispatch_request(permit, "B2", "400"))
        second = self.workbench.dispatch(dispatch_request(permit, "B2", "400"))
        self.assertTrue(first.accepted)
        self.assertEqual(second.reason, "already-executed")
        self.assertEqual(len(self.workbench.receipts("B2")), 1)

    def test_completed_lab_earns_separate_normal_permit(self):
        conditional = self.workbench.issue("B2").permit
        self.workbench.dispatch(dispatch_request(conditional, "B2", "600"))
        self.workbench.ingest(lab_completion("B2"))
        normal_issue = self.workbench.issue("B2")
        normal = normal_issue.permit
        self.assertEqual(normal.mode, "normal")
        self.assertTrue(normal.credit)
        self.assertEqual(normal.flow_limit, Decimal("1000"))
        self.assertNotEqual(normal.permit_id, conditional.permit_id)
        self.assertNotEqual(normal.evidence_digest, conditional.evidence_digest)

        result = self.workbench.dispatch(dispatch_request(normal, "B2", "1000"))
        self.assertTrue(result.accepted)
        self.assertEqual(result.accepted_flow, Decimal("1000"))
        # The executed conditional receipt is not rewritten in place.
        stored = self.workbench.ledger.permit(conditional.permit_id)
        self.assertEqual(stored.mode, "conditional")
        self.assertFalse(stored.credit)
        receipts = self.workbench.receipts("B2")
        self.assertEqual(
            [(item.declared_mode, item.credit) for item in receipts],
            [("conditional", False), ("normal", True)],
        )

    def test_unexecuted_conditional_cannot_use_superseded_evidence(self):
        permit = self.workbench.issue("B2").permit
        self.workbench.ingest(lab_completion("B2"))
        result = self.workbench.dispatch(dispatch_request(permit, "B2", "600"))
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "stale-evidence")
        self.assertEqual(self.workbench.receipts("B2"), ())


class StrictHoldStrategyTests(unittest.TestCase):
    def setUp(self):
        self.workbench = Workbench(strategy="strict-hold")
        self.workbench.ingest(demo_readings())

    def tearDown(self):
        self.workbench.close()

    def test_hold_creates_zero_flow_reservation(self):
        issued = self.workbench.issue("B2")
        self.assertFalse(issued.issued)
        self.assertFalse(issued.dispatchable)
        self.assertEqual(issued.reason, "held")
        self.assertEqual(self.workbench.permits("B2"), ())
        reservation = issued.reservation
        self.assertIsNotNone(reservation)
        self.assertEqual(reservation.mode, "hold")
        self.assertFalse(reservation.active)
        self.assertEqual(reservation.flow_limit, Decimal("0"))
        self.assertEqual(reservation.expected_evidence, "lab:sample")
        self.assertEqual(reservation.batch_id, "B2")
        self.assertTrue(reservation.evidence_digest)
        self.assertEqual(reservation.calibration, {"A": 7, "B": 4, "lab": 3})

    def test_hold_reservation_cannot_be_executed(self):
        reservation = self.workbench.issue("B2").reservation
        raw = dispatch_request(reservation, "B2", "600")
        raw["declared_mode"] = "hold"
        result = self.workbench.dispatch(raw)
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, "hold-not-executable")
        self.assertEqual(self.workbench.receipts("B2"), ())

    def test_hold_is_queryable_but_not_a_permit(self):
        reservation = self.workbench.issue("B2").reservation
        stored = self.workbench.reservations("B2")
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0].reservation_id, reservation.reservation_id)
        status, payload = handle_api(
            self.workbench, "GET", "/v1/reservations?batch_id=B2"
        )
        self.assertEqual(status, 200)
        self.assertFalse(payload["reservations"][0]["active"])
        self.assertFalse(payload["reservations"][0]["dispatchable"])

    def test_complete_batch_keeps_its_promise(self):
        issued = self.workbench.issue("B1")
        self.assertTrue(issued.issued)
        result = self.workbench.dispatch(dispatch_request(issued.permit, "B1", "850"))
        self.assertTrue(result.accepted)

    def test_lab_completion_unlocks_normal_permit(self):
        reservation = self.workbench.issue("B2").reservation
        self.workbench.ingest(lab_completion("B2"))
        issued = self.workbench.issue("B2")
        self.assertTrue(issued.issued)
        self.assertEqual(issued.permit.mode, "normal")
        self.assertEqual(issued.permit.flow_limit, Decimal("1000"))
        # The old reservation is unchanged and still not executable.
        still_held = self.workbench.ledger.reservation(reservation.reservation_id)
        self.assertFalse(still_held.active)
        self.assertEqual(still_held.mode, "hold")
        result = self.workbench.dispatch(dispatch_request(issued.permit, "B2", "1000"))
        self.assertTrue(result.accepted)


class SharedEvidenceInvariantTests(unittest.TestCase):
    def test_both_strategies_share_corrections_and_identity(self):
        with Workbench(strategy="strict-hold") as hold, Workbench(
            strategy="conditional"
        ) as conditional:
            for workbench in (hold, conditional):
                workbench.ingest(reversed(demo_readings()))
            hold_review = hold.review("B2")
            conditional_review = conditional.review("B2")
            self.assertEqual(
                hold_review.corrected_values, conditional_review.corrected_values
            )
            self.assertEqual(hold_review.evidence_digest, conditional_review.evidence_digest)
            self.assertEqual(hold_review.calibration, conditional_review.calibration)
            self.assertEqual(hold_review.batch_id, conditional_review.batch_id)
            self.assertEqual(
                hold_review.corrected_values, {"A": Decimal("0.20"), "B": Decimal("0.20")}
            )

    def test_viewing_diagnostics_does_not_consume_eligibility(self):
        with Workbench(strategy="conditional") as workbench:
            workbench.ingest(demo_readings())
            for _ in range(3):
                workbench.diagnose("B2")
                workbench.review("B2")
                workbench.issue_snapshot("B2")
                handle_api(workbench, "GET", "/v1/reviews?batch_id=B2")
            self.assertEqual(workbench.ledger.receipts("B2"), ())
            issued = workbench.issue("B2")
            self.assertTrue(issued.issued)


class PersistenceTests(unittest.TestCase):
    def test_reopen_keeps_strategy_permits_reservations_and_receipts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nhwatch.db"
            with Workbench(str(path), strategy="conditional") as first:
                first.ingest(demo_readings())
                permit = first.issue("B2").permit
                first.dispatch(dispatch_request(permit, "B2", "500"))
                digest = permit.evidence_digest
                calibration = dict(permit.calibration)
                conditional_permit_id = permit.permit_id
            with Workbench(str(path)) as reopened:
                self.assertEqual(reopened.strategy, "conditional")
                snapshot = reopened.snapshot("B2")
                self.assertEqual(snapshot["review"]["release_mode"], "conditional")
                self.assertEqual(snapshot["policy"]["strategy"], "conditional")
                stored = reopened.ledger.permit(conditional_permit_id)
                self.assertEqual(stored.evidence_digest, digest)
                self.assertEqual(stored.calibration, calibration)
                self.assertEqual(len(snapshot["receipts"]), 1)
                self.assertFalse(snapshot["receipts"][0]["credit"])
                # Strategy still drives issuance after reopen.
                reopened.ingest(lab_completion("B2"))
                normal = reopened.issue("B2").permit
                self.assertEqual(normal.mode, "normal")
                self.assertTrue(normal.credit)
            with Workbench(str(path)) as again:
                receipts = again.receipts("B2")
                self.assertEqual(len(receipts), 1)
                self.assertEqual(receipts[0].declared_mode, "conditional")
                reservation_rows = again.reservations("B2")
                self.assertEqual(reservation_rows, ())

    def test_reopen_keeps_hold_reservation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hold.db"
            with Workbench(str(path), strategy="strict-hold") as first:
                first.ingest(demo_readings())
                reservation = first.issue("B2").reservation
            with Workbench(str(path)) as reopened:
                stored = reopened.ledger.reservation(reservation.reservation_id)
                self.assertEqual(stored.mode, "hold")
                self.assertFalse(stored.active)
                self.assertFalse(stored.dispatchable)
                self.assertEqual(stored.expected_evidence, "lab:sample")
                self.assertEqual(reopened.strategy, "strict-hold")
                self.assertEqual(reopened.receipts("B2"), ())

    def test_policy_selection_is_monotonic_and_revisioned(self):
        with Workbench() as workbench:
            initial = workbench.ledger.policy()
            selected = workbench.select_strategy("conditional")
            self.assertEqual(selected["strategy"], "conditional")
            self.assertGreater(selected["revision"], initial.revision)
            again = workbench.select_strategy("conditional")
            self.assertEqual(again["revision"], selected["revision"])
            back = workbench.select_strategy("strict-hold")
            self.assertGreater(back["revision"], again["revision"])


class RejectionTests(unittest.TestCase):
    def setUp(self):
        self.workbench = Workbench(strategy="conditional")
        self.workbench.ingest(demo_readings())
        self.permit = self.workbench.issue("B2").permit

    def tearDown(self):
        self.workbench.close()

    def test_wrong_batch_is_rejected(self):
        raw = dispatch_request(self.permit, "B2", "400")
        raw["batch_id"] = "B1"
        result = self.workbench.dispatch(raw)
        self.assertEqual(result.reason, "wrong-batch")

    def test_stale_calibration_map_is_rejected(self):
        raw = dispatch_request(self.permit, "B2", "400")
        raw["calibration"] = {**self.permit.calibration, "B": 2}
        result = self.workbench.dispatch(raw)
        self.assertEqual(result.reason, "calibration-binding-mismatch")

    def test_stale_evidence_digest_is_rejected(self):
        raw = dispatch_request(self.permit, "B2", "400")
        raw["evidence_digest"] = "0" * 64
        result = self.workbench.dispatch(raw)
        self.assertEqual(result.reason, "evidence-mismatch")

    def test_old_revision_cannot_be_used(self):
        raw = dispatch_request(self.permit, "B2", "400")
        raw["calibration_revision"] = 6
        result = self.workbench.dispatch(raw)
        self.assertEqual(result.reason, "stale-calibration")

    def test_unknown_permit_is_rejected(self):
        raw = dispatch_request(self.permit, "B2", "400")
        raw["permit_id"] = "does-not-exist"
        result = self.workbench.dispatch(raw)
        self.assertEqual(result.reason, "unknown-permit")


class DemoTests(unittest.TestCase):
    def test_conditional_demo_path(self):
        with Workbench(strategy="conditional") as workbench:
            payload = demo_payload(workbench)
        self.assertEqual(payload["strategy"], "conditional")
        self.assertEqual(
            payload["issues"]["B2_before_lab"]["reason"], "conditional-issued"
        )
        self.assertTrue(payload["releases"]["B2_before_lab"]["accepted"])
        self.assertEqual(
            payload["releases"]["B2_before_lab"]["accepted_flow"], "600"
        )
        self.assertFalse(
            payload["releases"]["B2_before_lab_over_cap"]["accepted"]
        )
        self.assertEqual(
            payload["releases"]["B2_after_lab"]["accepted_flow"], "1000"
        )

    def test_hold_demo_path(self):
        with Workbench(strategy="strict-hold") as workbench:
            payload = demo_payload(workbench)
        self.assertEqual(payload["strategy"], "strict-hold")
        self.assertEqual(payload["issues"]["B2_before_lab"]["reason"], "held")
        self.assertFalse(payload["releases"]["B2_before_lab"]["accepted"])
        self.assertEqual(len(payload["reservations"]), 1)
        self.assertEqual(
            payload["releases"]["B2_after_lab"]["accepted_flow"], "1000"
        )
        self.assertEqual(payload["receipts"]["B2"][0]["declared_mode"], "normal")

    def test_http_policy_selection_round_trip(self):
        with Workbench() as workbench:
            status, payload = handle_api(
                workbench, "POST", "/v1/policy", {"strategy": "conditional"}
            )
            self.assertEqual(status, 200)
            self.assertEqual(payload["strategy"], "conditional")
            status, payload = handle_api(workbench, "GET", "/v1/policy")
            self.assertEqual(status, 200)
            self.assertEqual(payload["strategy"], "conditional")


if __name__ == "__main__":
    unittest.main()
