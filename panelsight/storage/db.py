"""SQLite inspection history with versioned migrations.

The full immutable automated result is stored as JSON plus normalized tables for querying.
Human reviews are append-only and never modify the automated result.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

from ..domain.models import HumanReview, InspectionResult
from ..utils.ids import utc_now

MIGRATIONS: list[tuple[int, str]] = [
    (1, """
    CREATE TABLE inspections (
        inspection_id TEXT PRIMARY KEY,
        job_fingerprint TEXT NOT NULL,
        created_at TEXT NOT NULL,
        completed_at TEXT,
        operator_id TEXT NOT NULL,
        project_id TEXT NOT NULL,
        panel_id TEXT NOT NULL,
        reference_id TEXT NOT NULL,
        reference_revision TEXT NOT NULL,
        reference_hash TEXT NOT NULL,
        reference_approved INTEGER NOT NULL,
        provider TEXT NOT NULL,
        model TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        prompt_hash TEXT NOT NULL,
        app_mode TEXT NOT NULL,
        simulated INTEGER NOT NULL,
        execution_state TEXT NOT NULL,
        verdict TEXT NOT NULL,
        release_authorized INTEGER NOT NULL,
        output_dir TEXT,
        result_json TEXT NOT NULL
    );
    CREATE INDEX ix_insp_created ON inspections(created_at);
    CREATE TABLE images (inspection_id TEXT NOT NULL REFERENCES inspections(inspection_id), image_id TEXT NOT NULL,
        file_name TEXT NOT NULL, sha256 TEXT NOT NULL, width_px INTEGER, height_px INTEGER, quality_json TEXT,
        PRIMARY KEY (inspection_id, image_id));
    CREATE TABLE rois (inspection_id TEXT NOT NULL REFERENCES inspections(inspection_id), roi_id TEXT NOT NULL,
        image_id TEXT NOT NULL, roi_type TEXT NOT NULL, bbox_json TEXT NOT NULL, padding_px INTEGER, source TEXT,
        status TEXT, PRIMARY KEY (inspection_id, roi_id));
    CREATE TABLE marks (inspection_id TEXT NOT NULL REFERENCES inspections(inspection_id), crop_id TEXT NOT NULL,
        mark INTEGER NOT NULL, candidate_id TEXT NOT NULL, bbox_orig_json TEXT NOT NULL, bbox_crop_json TEXT NOT NULL,
        PRIMARY KEY (inspection_id, crop_id, mark));
    CREATE TABLE observations (inspection_id TEXT NOT NULL REFERENCES inspections(inspection_id), crop_id TEXT NOT NULL,
        mark INTEGER NOT NULL, candidate_id TEXT NOT NULL, status TEXT NOT NULL, detected_label TEXT,
        terminal_label TEXT, orientation TEXT, issue TEXT);
    CREATE TABLE checks (inspection_id TEXT NOT NULL REFERENCES inspections(inspection_id), check_id TEXT NOT NULL,
        check_type TEXT NOT NULL, row_id TEXT, position INTEGER, terminal_id TEXT, expected TEXT, detected TEXT,
        result TEXT NOT NULL, issue_codes_json TEXT, evidence_json TEXT, PRIMARY KEY (inspection_id, check_id));
    CREATE TABLE issues (inspection_id TEXT NOT NULL REFERENCES inspections(inspection_id), seq INTEGER NOT NULL,
        code TEXT NOT NULL, severity TEXT NOT NULL, message TEXT NOT NULL, check_id TEXT, evidence_json TEXT,
        PRIMARY KEY (inspection_id, seq));
    CREATE TABLE reviews (review_id TEXT PRIMARY KEY, inspection_id TEXT NOT NULL REFERENCES inspections(inspection_id),
        reviewer_id TEXT NOT NULL, reviewed_at TEXT NOT NULL, reason TEXT NOT NULL, disposition TEXT NOT NULL,
        authorized INTEGER NOT NULL, simulated INTEGER NOT NULL);
    CREATE TABLE request_metrics (inspection_id TEXT NOT NULL REFERENCES inspections(inspection_id),
        request_id TEXT NOT NULL, correlation_id TEXT NOT NULL, crop_id TEXT NOT NULL, status TEXT NOT NULL,
        attempts INTEGER, latency_s REAL, queue_wait_s REAL, retry_delay_s REAL, input_tokens INTEGER,
        output_tokens INTEGER, cached_tokens INTEGER, thinking_tokens INTEGER, error TEXT);
    """),
    (2, """
    CREATE TRIGGER trg_inspections_immutable BEFORE UPDATE OF result_json, verdict ON inspections
    BEGIN SELECT RAISE(ABORT, 'automated inspection results are immutable'); END;
    CREATE TRIGGER trg_reviews_no_update BEFORE UPDATE ON reviews
    BEGIN SELECT RAISE(ABORT, 'reviews are append-only'); END;
    CREATE TRIGGER trg_reviews_no_delete BEFORE DELETE ON reviews
    BEGIN SELECT RAISE(ABORT, 'reviews are append-only'); END;
    """),
]

SCHEMA_VERSION = MIGRATIONS[-1][0]


class DuplicateInspectionError(ValueError):
    pass


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.migrate()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.path, timeout=30)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=FULL")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                conn.close()

    def migrate(self) -> int:
        with self.connect() as c:
            c.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
            done = {r[0] for r in c.execute("SELECT version FROM schema_migrations")}
            for version, sql in MIGRATIONS:
                if version not in done:
                    c.executescript("BEGIN;" + sql + f"INSERT INTO schema_migrations VALUES ({version}, '{utc_now()}');COMMIT;")
            return max(done | {v for v, _ in MIGRATIONS})

    def schema_version(self) -> int:
        with self.connect() as c:
            return c.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] or 0

    def get_fingerprint(self, inspection_id: str) -> Optional[str]:
        with self.connect() as c:
            r = c.execute("SELECT job_fingerprint FROM inspections WHERE inspection_id=?", (inspection_id,)).fetchone()
            return r[0] if r else None

    def save_result(self, res: InspectionResult) -> None:
        j = lambda o: json.dumps(o, default=str)  # noqa: E731
        with self.connect() as c:
            if c.execute("SELECT 1 FROM inspections WHERE inspection_id=?", (res.inspection_id,)).fetchone():
                raise DuplicateInspectionError(f"Inspection {res.inspection_id} already exists")
            c.execute("""INSERT INTO inspections VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                res.inspection_id, res.job_fingerprint, res.created_at, res.completed_at, res.operator_id,
                res.project_id, res.panel_id, res.reference_id, res.reference_revision, res.reference_hash,
                int(res.reference_approved), res.provider, res.model, res.prompt_version, res.prompt_hash,
                res.app_mode, int(res.simulated), res.execution_state.value, res.verdict.value,
                int(res.release_authorized), res.output_dir, res.model_dump_json()))
            c.executemany("INSERT INTO images VALUES (?,?,?,?,?,?,?)", [
                (res.inspection_id, i.image_id, i.file_name, i.sha256, i.width_px, i.height_px,
                 i.quality.model_dump_json() if i.quality else None) for i in res.images])
            c.executemany("INSERT INTO rois VALUES (?,?,?,?,?,?,?,?)", [
                (res.inspection_id, r.roi_id, r.source_image_id, r.roi_type.value, j(r.bbox_xyxy_px), r.padding_px,
                 r.source, r.status) for r in res.rois])
            c.executemany("INSERT INTO marks VALUES (?,?,?,?,?,?)", [
                (res.inspection_id, cr.crop_id, m.mark, m.candidate_id, j(m.bbox_xyxy_px), j(m.bbox_crop_px))
                for cr in res.crops for m in cr.marks])
            c.executemany("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?)", [
                (res.inspection_id, o.crop_id, o.mark, o.candidate_id, o.status, o.detected_label, o.terminal_label,
                 o.orientation, o.issue) for o in res.observations])
            c.executemany("INSERT INTO checks VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
                (res.inspection_id, k.check_id, k.check_type, k.row_id, k.position, k.terminal_id, k.expected,
                 k.detected, k.result, j([x.value for x in k.issue_codes]),
                 j([e.model_dump() for e in k.evidence])) for k in res.checks])
            c.executemany("INSERT INTO issues VALUES (?,?,?,?,?,?,?)", [
                (res.inspection_id, n, i.code.value, i.severity.value, i.message, i.check_id,
                 j([e.model_dump() for e in i.evidence])) for n, i in enumerate(res.issues, 1)])
            c.executemany("INSERT INTO request_metrics VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
                (res.inspection_id, m.request_id, m.correlation_id, m.crop_id, m.status, m.attempts, m.latency_s,
                 m.queue_wait_s, m.retry_delay_s, m.input_tokens, m.output_tokens, m.cached_tokens,
                 m.thinking_tokens, m.error) for m in res.request_metrics])

    def load_result(self, inspection_id: str) -> Optional[InspectionResult]:
        with self.connect() as c:
            r = c.execute("SELECT result_json FROM inspections WHERE inspection_id=?", (inspection_id,)).fetchone()
        if not r:
            return None
        res = InspectionResult.model_validate_json(r[0])
        res.reviews = self.list_reviews(inspection_id)
        return res

    def list_inspections(self, text: str = "", date_from: str = "", date_to: str = "", limit: int = 500) -> list[dict[str, Any]]:
        q = ("SELECT inspection_id, created_at, operator_id, project_id, panel_id, reference_id, reference_revision, "
             "provider, simulated, verdict, execution_state, release_authorized, output_dir FROM inspections WHERE 1=1")
        args: list[Any] = []
        if text:
            q += " AND (inspection_id LIKE ? OR project_id LIKE ? OR panel_id LIKE ? OR operator_id LIKE ?)"
            args += [f"%{text}%"] * 4
        if date_from:
            q += " AND created_at >= ?"
            args.append(date_from)
        if date_to:
            q += " AND created_at <= ?"
            args.append(date_to + "T23:59:59" if len(date_to) == 10 else date_to)
        q += " ORDER BY created_at DESC LIMIT ?"
        args.append(limit)
        with self.connect() as c:
            rows = [dict(r) for r in c.execute(q, args)]
            for r in rows:
                rv = c.execute("SELECT disposition, reviewer_id FROM reviews WHERE inspection_id=? "
                               "ORDER BY reviewed_at DESC LIMIT 1", (r["inspection_id"],)).fetchone()
                r["latest_review"] = f"{rv[0]} by {rv[1]}" if rv else ""
            return rows

    def add_review(self, rv: HumanReview) -> None:
        with self.connect() as c:
            if not c.execute("SELECT 1 FROM inspections WHERE inspection_id=?", (rv.inspection_id,)).fetchone():
                raise KeyError(f"Unknown inspection {rv.inspection_id}")
            c.execute("INSERT INTO reviews VALUES (?,?,?,?,?,?,?,?)", (
                rv.review_id, rv.inspection_id, rv.reviewer_id, rv.reviewed_at, rv.reason, rv.disposition,
                int(rv.authorized), int(rv.simulated)))

    def list_reviews(self, inspection_id: str) -> list[HumanReview]:
        with self.connect() as c:
            rows = c.execute("SELECT * FROM reviews WHERE inspection_id=? ORDER BY reviewed_at", (inspection_id,)).fetchall()
        return [HumanReview(review_id=r["review_id"], inspection_id=r["inspection_id"], reviewer_id=r["reviewer_id"],
                            reviewed_at=r["reviewed_at"], reason=r["reason"], disposition=r["disposition"],
                            authorized=bool(r["authorized"]), simulated=bool(r["simulated"])) for r in rows]

    def backup(self, dest: Path) -> Path:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            target = sqlite3.connect(dest)
            c.backup(target)
            target.close()
        return dest
