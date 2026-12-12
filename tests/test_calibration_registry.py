import unittest
from decimal import Decimal

from nhwatch.calibration_registry import (
    CalibrationBinding,
    CalibrationError,
    CalibrationRegistry,
    build_registry,
    stale_channels,
    upgrade_registry,
    zero_span_checks,
)


class TestCalibrationRegistry(unittest.TestCase):
    def setUp(self):
        self.registry = build_registry({"A": 7, "B": 4, "lab": 3})

    def test_accepts_exact_revision(self):
        self.assertTrue(self.registry.accepts("A", 7))
        self.assertFalse(self.registry.accepts("A", 6))

    def test_exposes_deterministic_map(self):
        self.assertEqual(self.registry.map(), {"A": 7, "B": 4, "lab": 3})

    def test_rejects_duplicate_channel(self):
        with self.assertRaises(CalibrationError):
            CalibrationRegistry((CalibrationBinding("A", 7), CalibrationBinding("A", 8)))

    def test_reports_stale_channels(self):
        self.assertEqual(stale_channels(self.registry, {"A": 7, "B": 2}), ("B",))

    def test_upgrade_is_monotonic(self):
        upgraded = upgrade_registry(self.registry, {"A": 8})
        self.assertEqual(upgraded.map()["A"], 8)
        with self.assertRaises(CalibrationError):
            upgrade_registry(upgraded, {"A": 8})

    def test_zero_span_check_marks_outlier(self):
        checks = zero_span_checks(self.registry, {"A": Decimal("2.1")})
        self.assertEqual(checks[0]["state"], "outside-calibration-span")
