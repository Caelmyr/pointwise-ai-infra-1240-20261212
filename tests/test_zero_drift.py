import unittest
from decimal import Decimal

from nhwatch.analyzer_intake import AnalyzerReading
from nhwatch.calibration_registry import build_registry
from nhwatch.fixtures import blind_batch, complete_batch, lab_completion
from nhwatch.zero_drift import diagnose_batch, zero_common_shift


REGISTRY = build_registry({"A": 7, "B": 4, "lab": 3})


def readings(rows):
    return tuple(AnalyzerReading.parse(row) for row in rows)


class TestZeroDrift(unittest.TestCase):
    def test_corrects_each_channel_before_comparison(self):
        diagnosis = diagnose_batch(readings(complete_batch()), "B1", REGISTRY)
        self.assertEqual(diagnosis.state, "normal")
        self.assertEqual(diagnosis.channel_values["A"], Decimal("0.10"))
        self.assertEqual(diagnosis.channel_values["B"], Decimal("0.10"))

    def test_missing_lab_is_blind_not_zero(self):
        diagnosis = diagnose_batch(readings(blind_batch()), "B2", REGISTRY)
        self.assertEqual(diagnosis.state, "blind")
        self.assertEqual(diagnosis.reason, "missing-lab")
        self.assertEqual(diagnosis.balanced_value, Decimal("0.20"))

    def test_common_shift_preserves_corrected_values(self):
        source = readings(complete_batch())
        baseline = diagnose_batch(source, "B1", REGISTRY)
        shifted = diagnose_batch(zero_common_shift(source, Decimal("9.5")), "B1", REGISTRY)
        self.assertEqual(baseline.channel_values, shifted.channel_values)

    def test_stale_calibration_is_isolated(self):
        rows = list(readings(complete_batch()))
        first = rows[0]
        rows[0] = AnalyzerReading(
            first.key,
            first.channel,
            first.batch_id,
            first.kind,
            first.value,
            6,
            first.evidence_revision,
        )
        diagnosis = diagnose_batch(rows, "B1", REGISTRY)
        self.assertEqual(diagnosis.state, "blind")
        self.assertIn("stale-calibration", [item["reason"] for item in diagnosis.isolated])

    def test_disagreeing_channels_are_inconsistent(self):
        rows = readings(complete_batch()) + readings(lab_completion("B1"))
        changed = [item for item in rows if item.key != "B1-A-sample"]
        changed.append(AnalyzerReading("B1-A-sample", "A", "B1", "sample", Decimal("1.1"), 7))
        diagnosis = diagnose_batch(changed, "B1", REGISTRY)
        self.assertEqual(diagnosis.reason, "channels-disagree")

    def test_order_does_not_change_digest(self):
        rows = readings(complete_batch())
        self.assertEqual(
            diagnose_batch(rows, "B1", REGISTRY).digest(),
            diagnose_batch(reversed(rows), "B1", REGISTRY).digest(),
        )
