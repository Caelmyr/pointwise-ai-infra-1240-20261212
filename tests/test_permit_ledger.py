import tempfile
import unittest
from pathlib import Path

from nhwatch.fixtures import complete_batch
from nhwatch.permit_ledger import PermitLedger, StoreError
from nhwatch.release_policy import ReleasePermit


def permit(batch_id="B1", digest="evidence-1"):
    return ReleasePermit(
        batch_id,
        "normal",
        True,
        None,
        __import__("decimal").Decimal("1000"),
        True,
        digest,
        {"A": 7, "B": 4, "lab": 3},
        "strict-hold",
        "outlet-release-2026.12",
        "complete-evidence",
    )


class TestPermitLedger(unittest.TestCase):
    def test_readings_round_trip_in_memory(self):
        ledger = PermitLedger()
        from nhwatch.analyzer_intake import AnalyzerReading
        ledger.save_readings(tuple(AnalyzerReading.parse(row) for row in complete_batch()))
        self.assertEqual(len(ledger.readings()), 5)
        ledger.close()

    def test_permit_identity_is_idempotent(self):
        ledger = PermitLedger()
        first = ledger.issue(permit())
        second = ledger.issue(permit())
        self.assertEqual(first.permit_id, second.permit_id)
        ledger.close()

    def test_policy_revision_is_persistent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.db"
            ledger = PermitLedger(path)
            changed = ledger.set_policy("strict-hold", "outlet-release-2026.12")
            ledger.close()
            reopened = PermitLedger(path)
            self.assertEqual(reopened.policy().revision, changed.revision)
            reopened.close()

    def test_receipt_is_unique(self):
        ledger = PermitLedger()
        stored = ledger.issue(permit())
        ledger.consume(stored.permit_id, "B1", 7, "900", "normal", stored.evidence_digest)
        with self.assertRaises(StoreError):
            ledger.consume(stored.permit_id, "B1", 7, "900", "normal", stored.evidence_digest)
        ledger.close()

    def test_wrong_batch_is_rejected(self):
        ledger = PermitLedger()
        stored = ledger.issue(permit())
        with self.assertRaises(StoreError):
            ledger.consume(stored.permit_id, "B2", 7, "900", "normal", stored.evidence_digest)
        ledger.close()

    def test_unknown_permit_has_stable_error(self):
        ledger = PermitLedger()
        with self.assertRaisesRegex(StoreError, "unknown-permit"):
            ledger.permit("missing")
        ledger.close()
