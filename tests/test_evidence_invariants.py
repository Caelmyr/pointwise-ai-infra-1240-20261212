"""Statistical and evidence invariants retained by the strategy work.

These cover the pieces the release strategy must not disturb: per-channel zero
correction, shift invariance of corrected values and digests, deterministic
handling of reordering/chunking/replay/conflict, explicit zero-water states and
exact calibration binding.
"""

import unittest
from decimal import Decimal

from nhwatch.analyzer_intake import (
    AnalyzerReading,
    current_readings,
    evidence_fingerprint,
    missing_roles,
    normalize_readings,
)
from nhwatch.calibration_registry import build_registry
from nhwatch.fixtures import blind_batch, complete_batch, lab_completion
from nhwatch.zero_drift import diagnose_batch, zero_water_profile
from nhwatch.workbench import Workbench


REGISTRY = build_registry({"A": 7, "B": 4, "lab": 3})


def parsed(rows):
    return tuple(AnalyzerReading.parse(row) for row in rows)


def shift_online(rows, offset):
    return tuple(
        AnalyzerReading(
            item.key,
            item.channel,
            item.batch_id,
            item.kind,
            item.value + offset if item.channel in {"A", "B"} else item.value,
            item.calibration_revision,
            item.evidence_revision,
            item.unit,
            item.source,
        )
        for item in rows
    )


class ZeroCorrectionTests(unittest.TestCase):
    def test_each_channel_subtracts_its_own_zero(self):
        diagnosis = diagnose_batch(parsed(complete_batch()), "B1", REGISTRY)
        self.assertEqual(diagnosis.channel_values, {"A": Decimal("0.10"), "B": Decimal("0.10")})
        self.assertEqual(diagnosis.zero_values, {"A": Decimal("0.80"), "B": Decimal("0.10")})
        self.assertEqual(diagnosis.lab_value, Decimal("0.10"))
        self.assertEqual(diagnosis.state, "normal")

    def test_raw_values_are_not_compared(self):
        raw = parsed(complete_batch())
        self.assertNotEqual(raw[0].value, raw[2].value)
        diagnosis = diagnose_batch(raw, "B1", REGISTRY)
        self.assertEqual(diagnosis.state, "normal")

    def test_common_shift_preserves_values_state_and_digest(self):
        base = parsed(complete_batch())
        baseline = diagnose_batch(base, "B1", REGISTRY)
        shifted = diagnose_batch(shift_online(base, Decimal("7.25")), "B1", REGISTRY)
        self.assertEqual(baseline.channel_values, shifted.channel_values)
        self.assertEqual(baseline.state, shifted.state)
        self.assertEqual(baseline.evidence_digest, shifted.evidence_digest)
        self.assertEqual(
            evidence_fingerprint(base), evidence_fingerprint(shift_online(base, Decimal("7.25")))
        )

    def test_zero_profile_reports_variance(self):
        rows = list(parsed(complete_batch()))
        rows.append(
            AnalyzerReading("B1-A-zero-2", "A", "B1", "zero", Decimal("0.82"), 7, 1)
        )
        states, variances = zero_water_profile(rows)
        self.assertEqual(states["A"], "varying")
        self.assertEqual(variances["A"], "0.0001")
        self.assertEqual(states["B"], "single-observation")


class EvidenceIntakeTests(unittest.TestCase):
    def test_reorder_chunk_and_split_are_deterministic(self):
        rows = parsed(complete_batch()) + parsed(blind_batch())
        whole = normalize_readings(rows)
        chunked = normalize_readings(rows[:3])
        chunked = normalize_readings(rows[3:], chunked.readings)
        reordered = normalize_readings(tuple(reversed(rows)))
        self.assertEqual(
            [item.payload() for item in whole.readings],
            [item.payload() for item in chunked.readings],
        )
        self.assertEqual(
            [item.payload() for item in whole.readings],
            [item.payload() for item in reordered.readings],
        )

    def test_conflict_does_not_overwrite_received_value(self):
        first = normalize_readings(parsed(blind_batch()))
        conflicting = normalize_readings(
            [{"key": "B2-A-sample", "channel": "A", "batch_id": "B2", "kind": "sample",
              "value": "9.99", "calibration_revision": 7}],
            first.readings,
        )
        self.assertEqual(len(conflicting.rejected), 1)
        kept = [item for item in conflicting.readings if item.key == "B2-A-sample"]
        self.assertEqual(kept[0].value, Decimal("1.00"))

    def test_same_identity_same_content_is_replay(self):
        first = normalize_readings(parsed(complete_batch()))
        again = normalize_readings(parsed(complete_batch()), first.readings)
        self.assertEqual(again.inserted, ())
        self.assertEqual(len(again.replayed), 5)

    def test_missing_roles_are_explicit(self):
        rows = parsed(blind_batch())
        self.assertIn("lab:sample", missing_roles(rows))
        self.assertNotIn("A:sample", missing_roles(rows))
        self.assertEqual(len(current_readings(rows)), 4)


class EmptyZeroTests(unittest.TestCase):
    def _without(self, key):
        return [item for item in parsed(complete_batch()) if item.key != key]

    def test_missing_zero_is_explicit_not_filled(self):
        diagnosis = diagnose_batch(self._without("B1-A-zero"), "B1", REGISTRY)
        self.assertEqual(diagnosis.state, "blind")
        self.assertEqual(diagnosis.reason, "missing-zero")
        self.assertEqual(diagnosis.zero_states["A"], "missing-zero")
        self.assertNotIn("A", diagnosis.channel_values)

    def test_empty_zero_is_explicit(self):
        rows = self._without("B1-A-zero")
        rows.append(AnalyzerReading("B1-A-zero", "A", "B1", "zero", Decimal("0"), 7))
        diagnosis = diagnose_batch(rows, "B1", REGISTRY)
        self.assertEqual(diagnosis.state, "blind")
        self.assertEqual(diagnosis.reason, "empty-zero")
        self.assertNotIn("A", diagnosis.channel_values)

    def test_missing_channel_is_explicit(self):
        rows = [item for item in parsed(complete_batch()) if item.channel != "B"]
        diagnosis = diagnose_batch(rows, "B1", REGISTRY)
        self.assertEqual(diagnosis.reason, "missing-channel")
        self.assertEqual(diagnosis.state, "blind")

    def test_zero_variance_state_is_reported(self):
        rows = list(parsed(blind_batch()))
        rows.append(
            AnalyzerReading("B2-A-zero-2", "A", "B2", "zero", Decimal("0.80"), 7, 1)
        )
        diagnosis = diagnose_batch(rows, "B2", REGISTRY)
        self.assertEqual(diagnosis.zero_states["A"], "zero-variance")
        self.assertEqual(diagnosis.zero_variance["A"], "0")
        self.assertEqual(diagnosis.state, "blind")
        self.assertEqual(diagnosis.reason, "missing-lab")

    def test_stale_calibration_is_isolated(self):
        rows = list(parsed(complete_batch()))
        stale = rows[0]
        rows[0] = AnalyzerReading(
            stale.key, stale.channel, stale.batch_id, stale.kind, stale.value, 6
        )
        diagnosis = diagnose_batch(rows, "B1", REGISTRY)
        self.assertIn("stale-calibration", [item["reason"] for item in diagnosis.isolated])
        self.assertNotIn("A", diagnosis.channel_values)


class CalibrationBindingTests(unittest.TestCase):
    def test_permit_binds_exact_revision_map(self):
        with Workbench(strategy="conditional") as workbench:
            workbench.ingest(complete_batch("C1"))
            permit = workbench.issue("C1").permit
            self.assertEqual(permit.calibration, {"A": 7, "B": 4, "lab": 3})
            raw = {
                "permit_id": permit.permit_id,
                "batch_id": "C1",
                "calibration_revision": 7,
                "declared_mode": "normal",
                "requested_flow": "500",
                "evidence_digest": permit.evidence_digest,
                "calibration": {"A": 7, "B": 4},
            }
            result = workbench.dispatch(raw)
            self.assertEqual(result.reason, "calibration-binding-mismatch")
            self.assertEqual(workbench.receipts("C1"), ())


if __name__ == "__main__":
    unittest.main()
