from __future__ import annotations

from decimal import Decimal
import random
import time
import tracemalloc

from nhwatch.analyzer_intake import AnalyzerReading, normalize_readings
from nhwatch.calibration_registry import build_registry
from nhwatch.zero_drift import diagnose_batch, zero_common_shift

from .contracts import BenchmarkStats, ReplayCase, ReplayReport


def calibration_registry():
    return build_registry(
        {"A": 7, "B": 4, "lab": 3},
        {"A": Decimal("2.0"), "B": Decimal("2.0"), "lab": Decimal("2.0")},
    )


def sample_rows(batch_id: str = "R-1", include_lab: bool = True) -> tuple[dict, ...]:
    rows = [
        {
            "key": "A-sample",
            "channel": "A",
            "batch_id": batch_id,
            "kind": "sample",
            "value": "0.90",
            "calibration_revision": 7,
        },
        {
            "key": "A-zero",
            "channel": "A",
            "batch_id": batch_id,
            "kind": "zero",
            "value": "0.80",
            "calibration_revision": 7,
        },
        {
            "key": "B-sample",
            "channel": "B",
            "batch_id": batch_id,
            "kind": "sample",
            "value": "0.20",
            "calibration_revision": 4,
        },
        {
            "key": "B-zero",
            "channel": "B",
            "batch_id": batch_id,
            "kind": "zero",
            "value": "0.10",
            "calibration_revision": 4,
        },
    ]
    if include_lab:
        rows.append({
            "key": "lab-sample",
            "channel": "lab",
            "batch_id": batch_id,
            "kind": "sample",
            "value": "0.10",
            "calibration_revision": 3,
            "source": "laboratory",
        })
    return tuple(rows)


def materialize(
    rows: tuple[dict | AnalyzerReading, ...] | list[dict | AnalyzerReading],
) -> tuple[AnalyzerReading, ...]:
    return tuple(
        row if isinstance(row, AnalyzerReading) else AnalyzerReading.parse(row)
        for row in rows
    )


def replay_probe(
    rng: random.Random | None = None,
    cases: int = 8,
) -> dict[str, object]:
    source = materialize(sample_rows())
    registry = calibration_registry()
    baseline = diagnose_batch(source, "R-1", registry)
    checks = []
    sample_count = max(1, int(cases))
    permutations = []
    for index in range(6):
        current = list(source)
        random.Random(index + 91).shuffle(current)
        permutations.append(diagnose_batch(current, "R-1", registry))
    checks.append(ReplayCase(
        "permutation",
        all(item.payload() == baseline.payload() for item in permutations),
        "same diagnosis",
        "same diagnosis" if all(
            item.payload() == baseline.payload() for item in permutations
        ) else "diagnosis changed",
    ))

    shifted = diagnose_batch(
        zero_common_shift(source, Decimal("12.5")),
        "R-1",
        registry,
    )
    checks.append(ReplayCase(
        "common-shift",
        shifted.channel_values == baseline.channel_values,
        "corrected values unchanged",
        str(shifted.channel_values),
    ))

    mixed = list(source) + list(source)
    normalized = normalize_readings(mixed)
    checks.append(ReplayCase(
        "duplicate-delivery",
        len(normalized.inserted) == len(source) and len(normalized.replayed) == len(source),
        "all duplicates replayed",
        f"{len(normalized.inserted)}/{len(normalized.replayed)}",
    ))

    blind = diagnose_batch(
        materialize(sample_rows(include_lab=False)),
        "R-1",
        registry,
    )
    checks.append(ReplayCase(
        "missing-lab",
        blind.state == "blind" and blind.reason == "missing-lab",
        "blind",
        f"{blind.state}/{blind.reason}",
    ))

    generator = rng or random.Random(1731)
    fuzz_cases = []
    for offset in range(sample_count):
        delta = Decimal(generator.randrange(-125, 126)) / Decimal(100)
        values = materialize(sample_rows(batch_id=f"F-{offset}"))
        left = diagnose_batch(values, f"F-{offset}", registry)
        right = diagnose_batch(
            zero_common_shift(values, delta),
            f"F-{offset}",
            registry,
        )
        fuzz_cases.append(left.channel_values == right.channel_values)
    checks.append(ReplayCase(
        "random-common-shift",
        all(fuzz_cases),
        "all shifts retained",
        f"{sum(fuzz_cases)}/{sample_count}",
    ))

    report = ReplayReport(
        sum(case.passed for case in checks),
        sum(not case.passed for case in checks),
        tuple(checks),
        baseline.evidence_digest == permutations[0].evidence_digest,
    )
    return report.payload()


def benchmark(items: int = 500) -> dict[str, object]:
    count = max(1, int(items))
    registry = calibration_registry()
    durations = []
    tracemalloc.start()
    started = time.perf_counter()
    for index in range(count):
        start = time.perf_counter()
        rows = materialize(sample_rows(batch_id=f"BENCH-{index}"))
        diagnose_batch(rows, f"BENCH-{index}", registry)
        durations.append(time.perf_counter() - start)
    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    ordered = sorted(durations)
    p95_index = min(len(ordered) - 1, max(0, int(len(ordered) * 0.95) - 1))
    p95_ms = ordered[p95_index] * 1000
    per_item = elapsed / count
    stats = BenchmarkStats(
        count,
        count,
        elapsed * 1000,
        p95_ms,
        peak,
        count / elapsed if elapsed else 0,
        per_item < 0.02,
    )
    return stats.payload()


def replay_summary(rows: tuple[dict, ...] | list[dict]) -> dict[str, object]:
    readings = materialize(rows)
    batch_ids = sorted({item.batch_id for item in readings})
    registry = calibration_registry()
    diagnoses = {
        batch_id: diagnose_batch(readings, batch_id, registry).payload()
        for batch_id in batch_ids
    }
    return {
        "batches": len(batch_ids),
        "readings": len(readings),
        "states": {
            batch_id: payload["state"]
            for batch_id, payload in diagnoses.items()
        },
        "digests": {
            batch_id: payload["evidence_digest"]
            for batch_id, payload in diagnoses.items()
        },
    }
