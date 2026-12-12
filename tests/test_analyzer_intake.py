import unittest

from nhwatch.analyzer_intake import (
    AnalyzerReading,
    ReadingError,
    current_readings,
    evidence_fingerprint,
    missing_roles,
    normalize_readings,
)


def row(key="A-s", channel="A", kind="sample", value="0.9", revision=1):
    return {
        "key": key,
        "channel": channel,
        "batch_id": "B",
        "kind": kind,
        "value": value,
        "calibration_revision": 7,
        "evidence_revision": revision,
    }


class TestAnalyzerIntake(unittest.TestCase):
    def test_parses_metric_reading(self):
        parsed = AnalyzerReading.parse(row())
        self.assertEqual(str(parsed.value), "0.9")
        self.assertEqual(parsed.unit, "mg/L")

    def test_converts_microgram_unit(self):
        parsed = AnalyzerReading.parse({**row(value="800"), "unit": "ug/L"})
        self.assertEqual(str(parsed.value), "0.800")

    def test_rejects_invalid_kind(self):
        with self.assertRaises(ReadingError):
            AnalyzerReading.parse({**row(), "kind": "calibration"})

    def test_identical_replay_is_idempotent(self):
        first = normalize_readings([row()])
        second = normalize_readings([row()], first.readings)
        self.assertEqual(second.inserted, ())
        self.assertEqual(len(second.replayed), 1)

    def test_conflict_keeps_prior_value(self):
        first = normalize_readings([row(value="0.9")])
        merged = normalize_readings([row(value="1.2")], first.readings)
        self.assertEqual(len(merged.rejected), 1)
        self.assertEqual(str(merged.readings[0].value), "0.9")

    def test_new_revision_deterministically_supersedes(self):
        readings = [AnalyzerReading.parse(row(revision=1)), AnalyzerReading.parse(row(revision=2, value="1.0"))]
        self.assertEqual(current_readings(reversed(readings))[0].evidence_revision, 2)
        self.assertEqual(evidence_fingerprint(readings), evidence_fingerprint(reversed(readings)))

    def test_missing_roles_are_explicit(self):
        readings = [AnalyzerReading.parse(row())]
        self.assertIn("A:zero", missing_roles(readings))
        self.assertIn("lab:sample", missing_roles(readings))

    def test_same_key_in_different_batches_is_not_merged(self):
        first = row()
        second = {**row(), "batch_id": "C"}
        merged = normalize_readings([first, second])
        self.assertEqual(len(merged.readings), 2)
