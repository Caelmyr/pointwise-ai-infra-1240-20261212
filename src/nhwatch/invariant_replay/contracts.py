from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ReplayCase:
    name: str
    passed: bool
    expected: str
    observed: str

    def payload(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "expected": self.expected,
            "observed": self.observed,
        }


@dataclass(frozen=True)
class BenchmarkStats:
    items: int
    attempts: int
    elapsed_ms: float
    p95_ms: float
    peak_bytes: int
    throughput_per_second: float
    linear_baseline_ok: bool

    def payload(self) -> dict[str, Any]:
        return {
            "items": self.items,
            "attempts": self.attempts,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "p95_ms": round(self.p95_ms, 3),
            "peak_bytes": self.peak_bytes,
            "throughput_per_second": round(self.throughput_per_second, 3),
            "linear_baseline_ok": self.linear_baseline_ok,
        }


@dataclass(frozen=True)
class ReplayReport:
    passed: int
    failed: int
    cases: tuple[ReplayCase, ...]
    digest_stable: bool

    def payload(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "failed": self.failed,
            "digest_stable": self.digest_stable,
            "cases": [case.payload() for case in self.cases],
        }
