import unittest

from nhwatch.invariant_replay import (
    benchmark,
    materialize,
    replay_probe,
    replay_summary,
    sample_rows,
)


class TestInvariantReplay(unittest.TestCase):
    def test_replay_report_covers_business_edges(self):
        report = replay_probe()
        self.assertEqual(report["failed"], 0)
        self.assertTrue(report["digest_stable"])

    def test_replay_is_deterministic(self):
        self.assertEqual(replay_probe(), replay_probe())

    def test_benchmark_reports_linear_baseline(self):
        stats = benchmark(30)
        self.assertEqual(stats["attempts"], 30)
        self.assertGreater(stats["peak_bytes"], 0)

    def test_sample_materialization_keeps_five_roles(self):
        self.assertEqual(len(materialize(sample_rows())), 5)

    def test_summary_uses_batch_identity(self):
        summary = replay_summary(materialize(sample_rows("R-9")))
        self.assertEqual(summary["states"], {"R-9": "normal"})

    def test_blind_fixture_is_replayable(self):
        summary = replay_summary(materialize(sample_rows("R-10", include_lab=False)))
        self.assertEqual(summary["states"], {"R-10": "blind"})
