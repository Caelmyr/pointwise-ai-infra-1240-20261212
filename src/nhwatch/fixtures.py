from __future__ import annotations


def complete_batch(batch_id: str = "B1") -> tuple[dict, ...]:
    return (
        {
            "key": f"{batch_id}-A-sample",
            "channel": "A",
            "batch_id": batch_id,
            "kind": "sample",
            "value": "0.90",
            "calibration_revision": 7,
            "source": "online-a",
        },
        {
            "key": f"{batch_id}-A-zero",
            "channel": "A",
            "batch_id": batch_id,
            "kind": "zero",
            "value": "0.80",
            "calibration_revision": 7,
            "source": "online-a",
        },
        {
            "key": f"{batch_id}-B-sample",
            "channel": "B",
            "batch_id": batch_id,
            "kind": "sample",
            "value": "0.20",
            "calibration_revision": 4,
            "source": "online-b",
        },
        {
            "key": f"{batch_id}-B-zero",
            "channel": "B",
            "batch_id": batch_id,
            "kind": "zero",
            "value": "0.10",
            "calibration_revision": 4,
            "source": "online-b",
        },
        {
            "key": f"{batch_id}-lab",
            "channel": "lab",
            "batch_id": batch_id,
            "kind": "sample",
            "value": "0.10",
            "calibration_revision": 3,
            "source": "laboratory",
        },
    )


def blind_batch(batch_id: str = "B2") -> tuple[dict, ...]:
    rows = list(complete_batch(batch_id))
    rows[0] = {**rows[0], "value": "1.00"}
    rows[2] = {**rows[2], "value": "0.30"}
    return tuple(row for row in rows if row["channel"] != "lab")


def lab_completion(batch_id: str = "B2") -> tuple[dict, ...]:
    return ({
        "key": f"{batch_id}-lab",
        "channel": "lab",
        "batch_id": batch_id,
        "kind": "sample",
        "value": "0.20",
        "calibration_revision": 3,
        "source": "laboratory",
    },)


def demo_readings() -> tuple[dict, ...]:
    return complete_batch("B1") + blind_batch("B2")


def reordered_demo() -> tuple[dict, ...]:
    return tuple(reversed(demo_readings()))


def append_lab_completion() -> tuple[dict, ...]:
    return demo_readings() + lab_completion("B2")
