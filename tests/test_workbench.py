import tempfile
import unittest
from pathlib import Path

from nhwatch.fixtures import blind_batch, complete_batch, demo_readings, reordered_demo
from nhwatch.http_api import handle_api
from nhwatch.workbench import Workbench, completion_preview, demo_payload


class TestWorkbench(unittest.TestCase):
    def test_demo_releases_complete_batch_only(self):
        with Workbench() as workbench:
            payload = demo_payload(workbench)
        self.assertTrue(payload["releases"]["B1"]["accepted"])
        self.assertFalse(payload["issues"]["B2_before_lab"]["issued"])
        self.assertFalse(payload["releases"]["B2_before_lab"]["accepted"])

    def test_delivery_order_does_not_change_batch_state(self):
        with Workbench() as left, Workbench() as right:
            left.ingest(demo_readings())
            right.ingest(reordered_demo())
            self.assertEqual(left.diagnose("B2").payload(), right.diagnose("B2").payload())

    def test_http_exposes_health_and_business_read(self):
        with Workbench() as workbench:
            workbench.ingest(complete_batch("H1"))
            self.assertEqual(handle_api(workbench, "GET", "/healthz")[0], 200)
            status, payload = handle_api(
                workbench,
                "GET",
                "/v1/diagnosis?batch_id=H1",
            )
            self.assertEqual(status, 200)
            self.assertEqual(payload["state"], "normal")

    def test_http_hold_response_does_not_claim_dispatchable(self):
        with Workbench() as workbench:
            workbench.ingest(blind_batch("H2"))
            status, payload = handle_api(
                workbench,
                "POST",
                "/v1/permits",
                {"batch_id": "H2", "strategy": "strict-hold"},
            )
        self.assertEqual(status, 409)
        self.assertFalse(payload["dispatchable"])

    def test_completion_preview_changes_without_issuing_permit(self):
        with Workbench() as workbench:
            workbench.ingest(blind_batch("B2"))
            comparison = completion_preview(workbench)
            self.assertEqual(comparison["status_after"], "complete")
            self.assertEqual(workbench.ledger.permits("B2"), ())

    def test_sqlite_reopen_preserves_release_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nhwatch.db"
            with Workbench(str(path)) as first:
                demo_payload(first)
            with Workbench(str(path)) as reopened:
                snapshot = reopened.snapshot("B1")
            self.assertEqual(snapshot["diagnosis"]["state"], "normal")
            self.assertEqual(len(snapshot["receipts"]), 1)

    def test_unknown_http_route_is_not_silently_accepted(self):
        with Workbench() as workbench:
            status, payload = handle_api(workbench, "GET", "/v1/unknown")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "not-found")
