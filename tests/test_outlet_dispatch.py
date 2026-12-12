import unittest

from nhwatch.outlet_dispatch import DispatchRequest, dispatch_preflight, release_outlet
from nhwatch.workbench import Workbench


class TestOutletDispatch(unittest.TestCase):
    def setUp(self):
        self.workbench = Workbench()
        self.workbench.ingest(__import__("nhwatch.fixtures", fromlist=["complete_batch"]).complete_batch())
        self.issued = self.workbench.issue("B1")
        self.permit = self.issued.permit

    def tearDown(self):
        self.workbench.close()

    def request(self, **changes):
        raw = {
            "permit_id": self.permit.permit_id,
            "batch_id": "B1",
            "calibration_revision": 7,
            "declared_mode": "normal",
            "requested_flow": "750",
            "evidence_digest": self.permit.evidence_digest,
            "calibration": self.permit.calibration,
        }
        raw.update(changes)
        return DispatchRequest.parse(raw)

    def test_valid_release_is_accepted(self):
        result = release_outlet(self.workbench.ledger, self.request())
        self.assertTrue(result.accepted)
        self.assertEqual(result.accepted_flow, __import__("decimal").Decimal("750"))

    def test_flow_above_cap_is_rejected(self):
        result = release_outlet(self.workbench.ledger, self.request(requested_flow="1001"))
        self.assertEqual(result.reason, "flow-exceeds-permit")

    def test_duplicate_release_is_rejected(self):
        release_outlet(self.workbench.ledger, self.request())
        duplicate = release_outlet(self.workbench.ledger, self.request())
        self.assertEqual(duplicate.reason, "already-executed")

    def test_batch_identity_is_checked(self):
        result = release_outlet(self.workbench.ledger, self.request(batch_id="B2"))
        self.assertEqual(result.reason, "wrong-batch")

    def test_calibration_binding_is_checked(self):
        calibration = dict(self.permit.calibration)
        calibration["B"] = 2
        result = release_outlet(self.workbench.ledger, self.request(calibration=calibration))
        self.assertEqual(result.reason, "calibration-binding-mismatch")

    def test_declared_mode_cannot_be_upgraded(self):
        result = release_outlet(self.workbench.ledger, self.request(declared_mode="conditional"))
        self.assertEqual(result.reason, "mode-mismatch")

    def test_preflight_does_not_consume_permit(self):
        preflight = dispatch_preflight(self.workbench.ledger, self.request())
        self.assertTrue(preflight["ready"])
        self.assertEqual(self.workbench.ledger.receipts("B1"), ())
