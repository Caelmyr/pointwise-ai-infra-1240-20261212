from __future__ import annotations

from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from threading import RLock

from nhwatch.analyzer_intake import AnalyzerReading, evidence_fingerprint

from .contracts import (
    PersistedPolicy,
    Receipt,
    StoreError,
    StoredPermit,
    StoredReservation,
)


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS readings(
    key TEXT NOT NULL,
    evidence_revision INTEGER NOT NULL,
    batch_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY(batch_id, channel, kind, key, evidence_revision)
);
CREATE TABLE IF NOT EXISTS permits(
    permit_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    active INTEGER NOT NULL,
    upper_bound TEXT,
    flow_limit TEXT NOT NULL,
    credit INTEGER NOT NULL,
    evidence_digest TEXT NOT NULL,
    calibration TEXT NOT NULL,
    strategy TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    reason TEXT NOT NULL,
    expected_evidence TEXT NOT NULL DEFAULT '',
    pending INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reservations(
    reservation_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL,
    evidence_digest TEXT NOT NULL,
    calibration TEXT NOT NULL,
    expected_evidence TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    strategy TEXT NOT NULL,
    reason TEXT NOT NULL,
    flow_limit TEXT NOT NULL,
    UNIQUE(batch_id, evidence_digest, strategy)
);
CREATE TABLE IF NOT EXISTS receipts(
    receipt_id TEXT PRIMARY KEY,
    permit_id TEXT NOT NULL UNIQUE,
    batch_id TEXT NOT NULL,
    calibration_revision INTEGER NOT NULL,
    requested_flow TEXT NOT NULL,
    accepted_flow TEXT NOT NULL,
    declared_mode TEXT NOT NULL,
    evidence_digest TEXT NOT NULL,
    credit INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS release_policy(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    strategy TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    revision INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS permits_batch ON permits(batch_id);
CREATE INDEX IF NOT EXISTS reservations_batch ON reservations(batch_id);
CREATE INDEX IF NOT EXISTS receipts_batch ON receipts(batch_id);
"""

PERMIT_COLUMNS = (
    ("expected_evidence", "TEXT NOT NULL DEFAULT ''"),
    ("pending", "INTEGER NOT NULL DEFAULT 0"),
)
RECEIPT_COLUMNS = (("credit", "INTEGER NOT NULL DEFAULT 0"),)


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


class PermitLedger:
    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self._lock = RLock()
        self.connection.executescript(SCHEMA)
        self._migrate()
        self.connection.execute(
            """
            INSERT OR IGNORE INTO release_policy
            VALUES(1,'strict-hold','outlet-release-2026.12',1)
            """
        )
        self.connection.commit()

    def _migrate(self) -> None:
        """Add columns/tables introduced after an earlier database was created."""
        for table, columns in (
            ("permits", PERMIT_COLUMNS),
            ("receipts", RECEIPT_COLUMNS),
        ):
            present = {
                row["name"]
                for row in self.connection.execute(
                    f"PRAGMA table_info({table})"
                ).fetchall()
            }
            for name, definition in columns:
                if name not in present:
                    self.connection.execute(
                        f"ALTER TABLE {table} ADD COLUMN {name} {definition}"
                    )
        self.connection.commit()

    def close(self) -> None:
        with self._lock:
            self.connection.close()

    def __enter__(self) -> "PermitLedger":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def save_readings(self, rows: tuple[AnalyzerReading, ...]) -> int:
        with self._lock, self.connection:
            for row in rows:
                self.connection.execute(
                    "INSERT OR REPLACE INTO readings VALUES(?,?,?,?,?,?)",
                    (
                        row.key,
                        row.evidence_revision,
                        row.batch_id,
                        row.channel,
                        row.kind,
                        json.dumps(row.canonical_payload(), sort_keys=True),
                    ),
                )
        return len(rows)

    def readings(self) -> tuple[AnalyzerReading, ...]:
        with self._lock:
            rows = self.connection.execute(
                """
                SELECT payload FROM readings
                ORDER BY batch_id,channel,kind,key,evidence_revision
                """
            ).fetchall()
        result = []
        for row in rows:
            try:
                result.append(AnalyzerReading.parse(json.loads(row["payload"])))
            except (ValueError, json.JSONDecodeError) as exc:
                raise StoreError("corrupt-reading") from exc
        return tuple(result)

    def issue(self, permit: object) -> StoredPermit:
        batch_id = str(getattr(permit, "batch_id"))
        mode = str(getattr(permit, "mode"))
        digest = str(getattr(permit, "evidence_digest"))
        strategy = str(getattr(permit, "strategy"))
        permit_id = sha256(
            f"{batch_id}:{digest}:{mode}:{strategy}".encode()
        ).hexdigest()
        upper = getattr(permit, "upper_bound")
        values = (
            permit_id,
            batch_id,
            mode,
            int(bool(getattr(permit, "active"))),
            None if upper is None else format(upper, "f"),
            format(getattr(permit, "flow_limit"), "f"),
            int(bool(getattr(permit, "credit"))),
            digest,
            json.dumps(dict(getattr(permit, "calibration")), sort_keys=True),
            strategy,
            str(getattr(permit, "rule_version")),
            str(getattr(permit, "reason")),
            str(getattr(permit, "expected_evidence", "")),
            int(bool(getattr(permit, "pending", False))),
        )
        with self._lock, self.connection:
            existing = self.connection.execute(
                "SELECT * FROM permits WHERE permit_id=?", (permit_id,)
            ).fetchone()
            if existing is None:
                self.connection.execute(
                    "INSERT INTO permits VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    values,
                )
        return self.permit(permit_id)

    def reserve(self, permit: object) -> StoredReservation:
        """Persist a non-dispatchable hold reservation bound to one evidence view."""
        batch_id = str(getattr(permit, "batch_id"))
        digest = str(getattr(permit, "evidence_digest"))
        strategy = str(getattr(permit, "strategy"))
        reservation_id = sha256(
            f"hold:{batch_id}:{digest}:{strategy}".encode()
        ).hexdigest()
        calibration = json.dumps(
            dict(getattr(permit, "calibration")), sort_keys=True
        )
        expected = str(getattr(permit, "expected_evidence", ""))
        with self._lock, self.connection:
            existing = self.connection.execute(
                "SELECT * FROM reservations WHERE reservation_id=?",
                (reservation_id,),
            ).fetchone()
            if existing is None:
                self.connection.execute(
                    "INSERT INTO reservations VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        reservation_id,
                        batch_id,
                        digest,
                        calibration,
                        expected,
                        str(getattr(permit, "rule_version")),
                        strategy,
                        str(getattr(permit, "reason")),
                        "0",
                    ),
                )
        return self.reservation(reservation_id)

    def reservation(self, reservation_id: str) -> StoredReservation:
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM reservations WHERE reservation_id=?",
                (reservation_id,),
            ).fetchone()
        if row is None:
            raise StoreError("unknown-reservation")
        return StoredReservation.from_row(row)

    def reservations(
        self, batch_id: str | None = None
    ) -> tuple[StoredReservation, ...]:
        with self._lock:
            if batch_id is None:
                rows = self.connection.execute(
                    "SELECT * FROM reservations ORDER BY rowid"
                ).fetchall()
            else:
                rows = self.connection.execute(
                    "SELECT * FROM reservations WHERE batch_id=? ORDER BY rowid",
                    (batch_id,),
                ).fetchall()
        return tuple(StoredReservation.from_row(row) for row in rows)

    def reservation_for_batch(
        self, batch_id: str, evidence_digest: str | None = None
    ) -> StoredReservation | None:
        rows = self.reservations(batch_id)
        if evidence_digest is not None:
            rows = tuple(item for item in rows if item.evidence_digest == evidence_digest)
        return rows[-1] if rows else None

    def permit(self, permit_id: str) -> StoredPermit:
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM permits WHERE permit_id=?", (permit_id,)
            ).fetchone()
        if row is None:
            raise StoreError("unknown-permit")
        return StoredPermit.from_row(row)

    def permits(self, batch_id: str | None = None) -> tuple[StoredPermit, ...]:
        with self._lock:
            if batch_id is None:
                rows = self.connection.execute(
                    "SELECT * FROM permits ORDER BY rowid"
                ).fetchall()
            else:
                rows = self.connection.execute(
                    "SELECT * FROM permits WHERE batch_id=? ORDER BY rowid",
                    (batch_id,),
                ).fetchall()
        return tuple(StoredPermit.from_row(row) for row in rows)

    def permit_for_batch(self, batch_id: str) -> StoredPermit | None:
        permits = self.permits(batch_id)
        active = [item for item in permits if item.active]
        return active[-1] if active else (permits[-1] if permits else None)

    def set_policy(
        self,
        strategy: str,
        rule_version: str,
        expected_revision: int | None = None,
    ) -> PersistedPolicy:
        current = self.policy()
        if expected_revision is not None and current.revision != expected_revision:
            raise StoreError("policy-revision-conflict")
        if _version_key(rule_version) < _version_key(current.rule_version):
            raise StoreError("rule-version-regression")
        if strategy not in {"strict-hold", "conditional"}:
            raise StoreError("unknown-strategy")
        if (
            strategy == current.strategy
            and rule_version == current.rule_version
        ):
            return current
        revision = current.revision + 1
        with self._lock, self.connection:
            self.connection.execute(
                """
                UPDATE release_policy
                SET strategy=?,rule_version=?,revision=?
                WHERE singleton=1
                """,
                (strategy, rule_version, revision),
            )
        return self.policy()

    def select_policy(self, strategy: str, rule_version: str | None = None) -> PersistedPolicy:
        """Persist the strategy used by review, issuance and dispatch together."""
        target = rule_version or self.policy().rule_version
        return self.set_policy(strategy, target)

    def policy(self) -> PersistedPolicy:
        with self._lock:
            row = self.connection.execute(
                "SELECT strategy,rule_version,revision FROM release_policy WHERE singleton=1"
            ).fetchone()
        if row is None:
            raise StoreError("missing-policy")
        return PersistedPolicy(row["strategy"], row["rule_version"], row["revision"])

    def _superseded(self, permit: StoredPermit) -> bool:
        """True when newer evidence exists for the batch than the permit binds.

        Only applies to still-pending terms (``pending``), so an executed receipt
        is never invalidated and a normal permit keeps its promise unless new
        evidence actually changed the batch view.
        """
        if not permit.pending:
            return False
        current = evidence_fingerprint(
            item for item in self.readings() if item.batch_id == permit.batch_id
        )
        return current != permit.evidence_digest

    def consume(
        self,
        permit_id: str,
        batch_id: str,
        calibration_revision: int,
        requested_flow: object,
        declared_mode: str,
        evidence_digest: str,
        calibration: dict[str, int] | None = None,
    ) -> Receipt:
        permit = self.permit(permit_id)
        if permit.batch_id != batch_id:
            raise StoreError("wrong-batch")
        if permit.mode == "hold":
            raise StoreError("hold-not-executable")
        if not permit.dispatchable:
            raise StoreError("inactive-permit")
        if declared_mode != permit.mode:
            raise StoreError("mode-mismatch")
        if evidence_digest != permit.evidence_digest:
            raise StoreError("evidence-mismatch")
        if self._superseded(permit):
            raise StoreError("stale-evidence")
        if calibration is not None and dict(calibration) != permit.calibration:
            raise StoreError("calibration-binding-mismatch")
        if permit.calibration.get("A") != calibration_revision:
            raise StoreError("stale-calibration")
        flow_text = str(requested_flow)
        flow = Decimal(flow_text)
        if flow <= 0:
            raise StoreError("invalid-flow")
        if flow > permit.flow_limit:
            raise StoreError("flow-exceeds-permit")
        receipt_id = sha256(
            f"{permit_id}:{batch_id}:{calibration_revision}".encode()
        ).hexdigest()
        with self._lock, self.connection:
            try:
                self.connection.execute(
                    "INSERT INTO receipts VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        receipt_id,
                        permit_id,
                        batch_id,
                        calibration_revision,
                        format(flow, "f"),
                        format(flow, "f"),
                        declared_mode,
                        evidence_digest,
                        int(permit.credit),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise StoreError("already-executed") from exc
        return self.receipt(receipt_id)

    def receipt(self, receipt_id: str) -> Receipt:
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM receipts WHERE receipt_id=?", (receipt_id,)
            ).fetchone()
        if row is None:
            raise StoreError("unknown-receipt")
        return Receipt.from_row(row)

    def receipts(self, batch_id: str | None = None) -> tuple[Receipt, ...]:
        with self._lock:
            if batch_id is None:
                rows = self.connection.execute(
                    "SELECT * FROM receipts ORDER BY rowid"
                ).fetchall()
            else:
                rows = self.connection.execute(
                    "SELECT * FROM receipts WHERE batch_id=? ORDER BY rowid",
                    (batch_id,),
                ).fetchall()
        return tuple(Receipt.from_row(row) for row in rows)
