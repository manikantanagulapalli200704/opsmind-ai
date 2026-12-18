"""Lightweight SQLite store for incidents, investigation history, engineer feedback, and runbooks."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from threading import Lock
from typing import Dict, List, Optional, Tuple

from app.data.synthetic_incidents import get_synthetic_incidents
from app.models.incident import (
    AnalyticsLatencyMetrics,
    AnalyticsMemoryUtilization,
    AnalyticsResponse,
    AnalyticsServiceBreakdown,
    AnalyticsTokenUsage,
    AnalyticsTrendPoint,
    EngineerFeedbackRecord,
    HindsightRetentionStatus,
    HypothesisDecision,
    Incident,
    IncidentAnalysisResponse,
    IncidentStatus,
    InvestigationHistoryRecord,
    LifecycleStage,
    MetricsSnapshot,
    ResolutionOutcome,
    RunbookRecord,
    Severity,
)

_INCIDENT_ID_RE = re.compile(r"^INC-\d{4}-(\d+)$")
_RUNBOOK_ID_RE = re.compile(r"^RB-\d{4}-(\d+)$")
_INIT_LOCKS_GUARD = Lock()
_INIT_LOCKS_BY_PATH: Dict[str, Lock] = {}


def _get_path_init_lock(db_path: str) -> Lock:
    key = str(Path(db_path).resolve())
    with _INIT_LOCKS_GUARD:
        lock = _INIT_LOCKS_BY_PATH.get(key)
        if lock is None:
            lock = Lock()
            _INIT_LOCKS_BY_PATH[key] = lock
        return lock


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _infer_category(tags: List[str], service: str, title: str) -> str:
    blob = " ".join([*(tags or []), service or "", title or ""]).lower()
    if any(k in blob for k in ("k8s", "kubernetes", "pod", "oom", "node", "crashloop", "eks", "aks", "gke")):
        return "kubernetes"
    if any(k in blob for k in ("postgres", "mysql", "sql", "db", "database", "pool", "deadlock", "replica")):
        return "database"
    if any(k in blob for k in ("redis", "cache", "memcache", "evict", "hit-rate", "ttl")):
        return "caching"
    if any(k in blob for k in ("dns", "vpc", "tls", "network", "gateway", "timeout", "ingress", "bgp", "latency", "502", "504")):
        return "networking"
    return "application"


class SQLiteStore:
    """Thread-safe local SQLite repository for Phase 5 persistence."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._lock = Lock()
        self._closed = False
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        path_lock = _get_path_init_lock(db_path)
        with path_lock:
            self._conn = sqlite3.connect(db_path, timeout=30.0, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            try:
                with self._lock:
                    self._conn.execute("PRAGMA foreign_keys = ON;")
                    self._conn.execute("PRAGMA busy_timeout = 10000;")
                    self._conn.execute("PRAGMA journal_mode = WAL;")
                    self._create_tables()
                    self._seed_synthetic_if_empty()
            except Exception:
                self._conn.close()
                self._closed = True
                raise

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._conn.close()
                self._closed = True

    def _create_tables(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS incidents (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                service TEXT NOT NULL,
                environment TEXT NOT NULL,
                severity TEXT NOT NULL,
                status TEXT NOT NULL,
                lifecycle_stage TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                duration_minutes INTEGER,
                reporter TEXT NOT NULL,
                blast_radius TEXT NOT NULL,
                symptoms TEXT NOT NULL,
                logs TEXT NOT NULL,
                tags_json TEXT NOT NULL,
                metrics_json TEXT,
                root_cause_summary TEXT,
                resolution_notes TEXT,
                verified_at TEXT,
                verified_by TEXT,
                source TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS investigations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
                analyzed_at TEXT NOT NULL,
                use_memory INTEGER NOT NULL,
                bank_id TEXT,
                response_json TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_investigations_incident
                ON investigations(incident_id, id DESC);

            CREATE TABLE IF NOT EXISTS engineer_feedback (
                feedback_id TEXT PRIMARY KEY,
                incident_id TEXT NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
                hypothesis_decision TEXT NOT NULL,
                original_ai_hypothesis TEXT,
                engineer_verified_root_cause TEXT NOT NULL,
                actual_remediation TEXT NOT NULL,
                resolution_outcome TEXT NOT NULL,
                is_verified INTEGER NOT NULL,
                supporting_evidence_json TEXT NOT NULL,
                engineer_notes TEXT,
                verified_by TEXT NOT NULL,
                verification_timestamp TEXT NOT NULL,
                created_at TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                hindsight_retention_status TEXT NOT NULL,
                hindsight_retained INTEGER NOT NULL DEFAULT 0,
                hindsight_deduplicated INTEGER NOT NULL DEFAULT 0,
                hindsight_retryable INTEGER NOT NULL DEFAULT 0,
                hindsight_bank_id TEXT,
                hindsight_document_id TEXT,
                hindsight_items_count INTEGER NOT NULL DEFAULT 0,
                hindsight_error TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_feedback_incident
                ON engineer_feedback(incident_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS retained_memories (
                idempotency_key TEXT NOT NULL,
                bank_id TEXT NOT NULL,
                incident_id TEXT NOT NULL,
                document_id TEXT NOT NULL,
                items_count INTEGER NOT NULL DEFAULT 1,
                retained_at TEXT NOT NULL,
                PRIMARY KEY (idempotency_key, bank_id)
            );

            CREATE TABLE IF NOT EXISTS runbooks (
                runbook_id TEXT PRIMARY KEY,
                incident_id TEXT NOT NULL,
                feedback_id TEXT NOT NULL,
                title TEXT NOT NULL,
                service TEXT NOT NULL,
                category TEXT NOT NULL,
                severity TEXT NOT NULL,
                verified_root_cause TEXT NOT NULL,
                diagnostic_steps_json TEXT NOT NULL,
                remediation_steps_json TEXT NOT NULL,
                risks_json TEXT NOT NULL,
                rollback_instructions_json TEXT NOT NULL,
                advisory_only INTEGER NOT NULL DEFAULT 1,
                created_by TEXT NOT NULL,
                verified_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                hindsight_document_id TEXT,
                UNIQUE (incident_id, feedback_id)
            );

            CREATE INDEX IF NOT EXISTS idx_runbooks_created
                ON runbooks(created_at DESC);
            """
        )
        self._conn.commit()

    def _seed_synthetic_if_empty(self) -> None:
        row = self._conn.execute("SELECT COUNT(*) AS cnt FROM incidents").fetchone()
        if row is not None and int(row["cnt"]) > 0:
            return
        for inc in get_synthetic_incidents():
            self._insert_incident_locked(inc)
        self._conn.commit()

    def _insert_incident_locked(self, inc: Incident) -> None:
        self._conn.execute(
            """
            INSERT INTO incidents (
                id, title, service, environment, severity, status, lifecycle_stage,
                created_at, updated_at, duration_minutes, reporter, blast_radius,
                symptoms, logs, tags_json, metrics_json, root_cause_summary,
                resolution_notes, verified_at, verified_by, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                inc.id,
                inc.title,
                inc.service,
                inc.environment,
                inc.severity.value,
                inc.status.value,
                inc.lifecycle_stage.value,
                inc.created_at,
                inc.updated_at,
                inc.duration_minutes,
                inc.reporter,
                inc.blast_radius,
                inc.symptoms,
                inc.logs,
                json.dumps(inc.tags),
                inc.metrics.model_dump_json() if inc.metrics is not None else None,
                inc.root_cause_summary,
                inc.resolution_notes,
                inc.verified_at,
                inc.verified_by,
                inc.source,
            ),
        )

    @staticmethod
    def _row_to_incident(row: sqlite3.Row) -> Incident:
        metrics = (
            MetricsSnapshot.model_validate_json(row["metrics_json"])
            if row["metrics_json"]
            else None
        )
        return Incident(
            id=row["id"],
            title=row["title"],
            service=row["service"],
            environment=row["environment"],
            severity=Severity(row["severity"]),
            status=IncidentStatus(row["status"]),
            lifecycle_stage=LifecycleStage(row["lifecycle_stage"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            duration_minutes=row["duration_minutes"],
            reporter=row["reporter"],
            blast_radius=row["blast_radius"],
            symptoms=row["symptoms"],
            logs=row["logs"],
            tags=json.loads(row["tags_json"]),
            metrics=metrics,
            root_cause_summary=row["root_cause_summary"],
            resolution_notes=row["resolution_notes"],
            verified_at=row["verified_at"],
            verified_by=row["verified_by"],
            source=row["source"],
        )

    def next_incident_id(self) -> str:
        with self._lock:
            rows = self._conn.execute("SELECT id FROM incidents").fetchall()
        max_seq = 412
        for row in rows:
            match = _INCIDENT_ID_RE.match(row["id"])
            if match:
                max_seq = max(max_seq, int(match.group(1)))
        return f"INC-2026-{max_seq + 1:04d}"

    def list_incidents(self) -> List[Incident]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM incidents ORDER BY created_at DESC"
            ).fetchall()
        return [self._row_to_incident(row) for row in rows]

    def get_incident(self, incident_id: str) -> Optional[Incident]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone()
        return self._row_to_incident(row) if row is not None else None

    def create_incident(self, incident: Incident) -> Incident:
        with self._lock:
            self._insert_incident_locked(incident)
            self._conn.commit()
        return incident

    def update_incident_state(
        self,
        incident_id: str,
        status: IncidentStatus,
        lifecycle_stage: LifecycleStage,
        updated_at: str,
        root_cause_summary: Optional[str] = None,
        resolution_notes: Optional[str] = None,
        verified_at: Optional[str] = None,
        verified_by: Optional[str] = None,
    ) -> Optional[Incident]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone()
            if row is None:
                return None

            new_rc = root_cause_summary if root_cause_summary is not None else row["root_cause_summary"]
            new_res = resolution_notes if resolution_notes is not None else row["resolution_notes"]
            new_vat = verified_at if verified_at is not None else row["verified_at"]
            new_vby = verified_by if verified_by is not None else row["verified_by"]

            self._conn.execute(
                """
                UPDATE incidents
                SET status = ?, lifecycle_stage = ?, updated_at = ?,
                    root_cause_summary = ?, resolution_notes = ?,
                    verified_at = ?, verified_by = ?
                WHERE id = ?
                """,
                (
                    status.value,
                    lifecycle_stage.value,
                    updated_at,
                    new_rc,
                    new_res,
                    new_vat,
                    new_vby,
                    incident_id,
                ),
            )
            self._conn.commit()
            updated = self._conn.execute(
                "SELECT * FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone()
        return self._row_to_incident(updated) if updated is not None else None

    def save_investigation(
        self,
        incident_id: str,
        use_memory: bool,
        bank_id: Optional[str],
        analysis: IncidentAnalysisResponse,
    ) -> int:
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT INTO investigations (incident_id, analyzed_at, use_memory, bank_id, response_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    incident_id,
                    analysis.analyzed_at,
                    1 if use_memory else 0,
                    bank_id,
                    analysis.model_dump_json(),
                ),
            )
            self._conn.commit()
            return int(cursor.lastrowid)

    def list_investigations(self, incident_id: str) -> List[InvestigationHistoryRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM investigations WHERE incident_id = ? ORDER BY id DESC",
                (incident_id,),
            ).fetchall()
        return [
            InvestigationHistoryRecord(
                investigation_id=int(row["id"]),
                incident_id=row["incident_id"],
                analyzed_at=row["analyzed_at"],
                use_memory=bool(row["use_memory"]),
                bank_id=row["bank_id"],
                analysis=IncidentAnalysisResponse.model_validate_json(row["response_json"]),
            )
            for row in rows
        ]

    def get_latest_ai_hypothesis(self, incident_id: str) -> Optional[str]:
        """Return the top AI hypothesis from the latest stored investigation without modifying it."""
        records = self.list_investigations(incident_id)
        for rec in records:
            sa = rec.analysis.structured_analysis
            if sa and sa.root_cause_hypotheses:
                return sa.root_cause_hypotheses[0].hypothesis
        return None

    @staticmethod
    def _row_to_feedback(row: sqlite3.Row) -> EngineerFeedbackRecord:
        return EngineerFeedbackRecord(
            feedback_id=row["feedback_id"],
            incident_id=row["incident_id"],
            hypothesis_decision=HypothesisDecision(row["hypothesis_decision"]),
            original_ai_hypothesis=row["original_ai_hypothesis"],
            engineer_verified_root_cause=row["engineer_verified_root_cause"],
            actual_remediation=row["actual_remediation"],
            resolution_outcome=ResolutionOutcome(row["resolution_outcome"]),
            is_verified=bool(row["is_verified"]),
            supporting_evidence=json.loads(row["supporting_evidence_json"]),
            engineer_notes=row["engineer_notes"],
            verified_by=row["verified_by"],
            verification_timestamp=row["verification_timestamp"],
            created_at=row["created_at"],
            idempotency_key=row["idempotency_key"],
            hindsight_retention=HindsightRetentionStatus(
                status=row["hindsight_retention_status"],
                retained=bool(row["hindsight_retained"]),
                deduplicated=bool(row["hindsight_deduplicated"]),
                retryable=bool(row["hindsight_retryable"]),
                bank_id=row["hindsight_bank_id"],
                document_id=row["hindsight_document_id"],
                items_count=int(row["hindsight_items_count"]),
                error_detail=row["hindsight_error"],
            ),
        )

    def get_feedback_by_idempotency_key(
        self, idempotency_key: str
    ) -> Optional[EngineerFeedbackRecord]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM engineer_feedback WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
        return self._row_to_feedback(row) if row is not None else None

    def get_feedback(self, feedback_id: str) -> Optional[EngineerFeedbackRecord]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM engineer_feedback WHERE feedback_id = ?",
                (feedback_id,),
            ).fetchone()
        return self._row_to_feedback(row) if row is not None else None

    def list_feedback(self, incident_id: str) -> List[EngineerFeedbackRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM engineer_feedback WHERE incident_id = ? ORDER BY created_at DESC",
                (incident_id,),
            ).fetchall()
        return [self._row_to_feedback(row) for row in rows]

    def has_verified_feedback(self, incident_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM engineer_feedback
                WHERE incident_id = ? AND is_verified = 1 AND resolution_outcome = 'successful'
                """,
                (incident_id,),
            ).fetchone()
        return bool(row is not None and int(row["cnt"]) > 0)

    def save_feedback(self, record: EngineerFeedbackRecord) -> EngineerFeedbackRecord:
        r = record.hindsight_retention
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO engineer_feedback (
                    feedback_id, incident_id, hypothesis_decision, original_ai_hypothesis,
                    engineer_verified_root_cause, actual_remediation, resolution_outcome,
                    is_verified, supporting_evidence_json, engineer_notes,
                    verified_by, verification_timestamp, created_at, idempotency_key,
                    hindsight_retention_status, hindsight_retained, hindsight_deduplicated,
                    hindsight_retryable, hindsight_bank_id, hindsight_document_id,
                    hindsight_items_count, hindsight_error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.feedback_id,
                    record.incident_id,
                    record.hypothesis_decision.value,
                    record.original_ai_hypothesis,
                    record.engineer_verified_root_cause,
                    record.actual_remediation,
                    record.resolution_outcome.value,
                    1 if record.is_verified else 0,
                    json.dumps(record.supporting_evidence),
                    record.engineer_notes,
                    record.verified_by,
                    record.verification_timestamp,
                    record.created_at,
                    record.idempotency_key,
                    r.status,
                    1 if r.retained else 0,
                    1 if r.deduplicated else 0,
                    1 if r.retryable else 0,
                    r.bank_id,
                    r.document_id,
                    r.items_count,
                    r.error_detail,
                ),
            )
            self._conn.commit()
        return record

    def update_feedback_retention(
        self,
        feedback_id: str,
        retention: HindsightRetentionStatus,
    ) -> Optional[EngineerFeedbackRecord]:
        with self._lock:
            self._conn.execute(
                """
                UPDATE engineer_feedback
                SET hindsight_retention_status = ?,
                    hindsight_retained = ?,
                    hindsight_deduplicated = ?,
                    hindsight_retryable = ?,
                    hindsight_bank_id = ?,
                    hindsight_document_id = ?,
                    hindsight_items_count = ?,
                    hindsight_error = ?
                WHERE feedback_id = ?
                """,
                (
                    retention.status,
                    1 if retention.retained else 0,
                    1 if retention.deduplicated else 0,
                    1 if retention.retryable else 0,
                    retention.bank_id,
                    retention.document_id,
                    retention.items_count,
                    retention.error_detail,
                    feedback_id,
                ),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM engineer_feedback WHERE feedback_id = ?",
                (feedback_id,),
            ).fetchone()
        return self._row_to_feedback(row) if row is not None else None

    def get_retained_memory_ledger(
        self, idempotency_key: str, bank_id: str
    ) -> Optional[Tuple[str, int]]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT document_id, items_count FROM retained_memories
                WHERE idempotency_key = ? AND bank_id = ?
                """,
                (idempotency_key, bank_id),
            ).fetchone()
        if row is None:
            return None
        return str(row["document_id"]), int(row["items_count"])

    def record_retained_memory(
        self,
        idempotency_key: str,
        bank_id: str,
        incident_id: str,
        document_id: str,
        items_count: int,
        retained_at: str,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO retained_memories (
                    idempotency_key, bank_id, incident_id, document_id, items_count, retained_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (idempotency_key, bank_id, incident_id, document_id, items_count, retained_at),
            )
            self._conn.commit()

    def get_latest_verified_feedback(self, incident_id: str) -> Optional[EngineerFeedbackRecord]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM engineer_feedback
                WHERE incident_id = ? AND is_verified = 1 AND resolution_outcome = 'successful'
                ORDER BY created_at DESC, rowid DESC
                LIMIT 1
                """,
                (incident_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_feedback(row)

    def next_runbook_id(self) -> str:
        year = datetime.now(timezone.utc).year
        with self._lock:
            rows = self._conn.execute("SELECT runbook_id FROM runbooks").fetchall()
        max_seq = 0
        for row in rows:
            match = _RUNBOOK_ID_RE.match(str(row["runbook_id"]))
            if match:
                max_seq = max(max_seq, int(match.group(1)))
        return f"RB-{year}-{max_seq + 1:03d}"

    def get_runbook_by_source(self, incident_id: str, feedback_id: str) -> Optional[RunbookRecord]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM runbooks WHERE incident_id = ? AND feedback_id = ?",
                (incident_id, feedback_id),
            ).fetchone()
        return self._row_to_runbook(row) if row is not None else None

    def create_runbook(self, record: RunbookRecord) -> RunbookRecord:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO runbooks (
                    runbook_id, incident_id, feedback_id, title, service, category,
                    severity, verified_root_cause, diagnostic_steps_json,
                    remediation_steps_json, risks_json, rollback_instructions_json,
                    advisory_only, created_by, verified_at, created_at, hindsight_document_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.runbook_id,
                    record.incident_id,
                    record.feedback_id,
                    record.title,
                    record.service,
                    record.category,
                    record.severity,
                    record.verified_root_cause,
                    json.dumps(record.diagnostic_steps),
                    json.dumps(record.remediation_steps),
                    json.dumps(record.risks),
                    json.dumps(record.rollback_instructions),
                    1,
                    record.created_by,
                    record.verified_at,
                    record.created_at,
                    record.hindsight_document_id,
                ),
            )
            self._conn.commit()
        return record

    def get_runbook(self, runbook_id: str) -> Optional[RunbookRecord]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM runbooks WHERE runbook_id = ?",
                (runbook_id,),
            ).fetchone()
        return self._row_to_runbook(row) if row is not None else None

    def list_runbooks(
        self,
        service: Optional[str] = None,
        category: Optional[str] = None,
    ) -> List[RunbookRecord]:
        query = "SELECT * FROM runbooks WHERE 1=1"
        params: List[str] = []
        if service and service.strip():
            query += " AND LOWER(service) = LOWER(?)"
            params.append(service.strip())
        if category and category.strip():
            query += " AND LOWER(category) = LOWER(?)"
            params.append(category.strip())
        query += " ORDER BY created_at DESC"
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [self._row_to_runbook(row) for row in rows]

    @staticmethod
    def _row_to_runbook(row: sqlite3.Row) -> RunbookRecord:
        return RunbookRecord(
            runbook_id=str(row["runbook_id"]),
            incident_id=str(row["incident_id"]),
            feedback_id=str(row["feedback_id"]),
            title=str(row["title"]),
            service=str(row["service"]),
            category=str(row["category"]),
            severity=str(row["severity"]),
            verified_root_cause=str(row["verified_root_cause"]),
            diagnostic_steps=json.loads(row["diagnostic_steps_json"] or "[]"),
            remediation_steps=json.loads(row["remediation_steps_json"] or "[]"),
            risks=json.loads(row["risks_json"] or "[]"),
            rollback_instructions=json.loads(row["rollback_instructions_json"] or "[]"),
            advisory_only=True,
            created_by=str(row["created_by"]),
            verified_at=str(row["verified_at"]),
            created_at=str(row["created_at"]),
            hindsight_document_id=row["hindsight_document_id"],
        )

    def get_analytics(self) -> AnalyticsResponse:
        with self._lock:
            inc_rows = self._conn.execute(
                "SELECT id, title, service, severity, status, lifecycle_stage, tags_json, created_at FROM incidents"
            ).fetchall()
            inv_rows = self._conn.execute(
                "SELECT incident_id, analyzed_at, use_memory, response_json FROM investigations"
            ).fetchall()
            fb_rows = self._conn.execute(
                """
                SELECT incident_id, is_verified, resolution_outcome, hindsight_retention_status,
                       hindsight_retained, verification_timestamp, created_at
                FROM engineer_feedback
                """
            ).fetchall()
            runbook_row = self._conn.execute("SELECT COUNT(*) AS cnt FROM runbooks").fetchone()

        total_runbooks = int(runbook_row["cnt"]) if runbook_row is not None else 0

        severity_dist: Dict[str, int] = {"SEV-1": 0, "SEV-2": 0, "SEV-3": 0}
        lifecycle_dist: Dict[str, int] = {
            "submitted": 0,
            "analyzed": 0,
            "under_investigation": 0,
            "resolved": 0,
            "verified": 0,
        }
        status_dist: Dict[str, int] = {
            "open": 0,
            "investigating": 0,
            "mitigated": 0,
            "resolved": 0,
        }
        category_dist: Dict[str, int] = {}
        service_map: Dict[str, Dict[str, int]] = {}
        trends_map: Dict[str, Dict[str, int]] = {}

        def _trend_bucket(date_key: str) -> Dict[str, int]:
            day = (date_key or "")[:10] or "unknown"
            if day not in trends_map:
                trends_map[day] = {
                    "incidents_created": 0,
                    "investigations_run": 0,
                    "verified_feedback_count": 0,
                    "retained_learning_count": 0,
                }
            return trends_map[day]

        verified_incident_ids = set()
        for row in inc_rows:
            sev = str(row["severity"])
            severity_dist[sev] = severity_dist.get(sev, 0) + 1

            stage = str(row["lifecycle_stage"])
            lifecycle_dist[stage] = lifecycle_dist.get(stage, 0) + 1
            if stage == "verified":
                verified_incident_ids.add(str(row["id"]))

            st = str(row["status"])
            status_dist[st] = status_dist.get(st, 0) + 1

            tags = json.loads(row["tags_json"] or "[]")
            cat = _infer_category(tags, str(row["service"]), str(row["title"]))
            category_dist[cat] = category_dist.get(cat, 0) + 1

            svc = str(row["service"])
            if svc not in service_map:
                service_map[svc] = {"incident_count": 0, "verified_count": 0}
            service_map[svc]["incident_count"] += 1
            if stage == "verified":
                service_map[svc]["verified_count"] += 1

            _trend_bucket(str(row["created_at"]))["incidents_created"] += 1

        all_latencies: List[int] = []
        cold_latencies: List[int] = []
        mem_latencies: List[int] = []
        memory_enabled_count = 0
        cold_start_count = 0
        recalled_counts: List[int] = []
        hits_count = 0
        prompt_tokens = 0
        completion_tokens = 0
        total_tokens = 0
        token_analyses = 0

        for row in inv_rows:
            use_mem = bool(row["use_memory"])
            if use_mem:
                memory_enabled_count += 1
            else:
                cold_start_count += 1

            _trend_bucket(str(row["analyzed_at"]))["investigations_run"] += 1

            try:
                payload = json.loads(row["response_json"] or "{}")
            except Exception:
                payload = {}

            telem = payload.get("analysis_telemetry") or (
                (payload.get("structured_analysis") or {}).get("telemetry_metrics") or {}
            )
            latency = telem.get("analysis_latency_ms")
            if isinstance(latency, (int, float)) and latency >= 0:
                lat_int = int(latency)
                all_latencies.append(lat_int)
                if use_mem:
                    mem_latencies.append(lat_int)
                else:
                    cold_latencies.append(lat_int)

            recall_cnt = telem.get("retrieved_memory_count")
            if recall_cnt is None:
                recall_cnt = telem.get("memory_recall_count")
            if isinstance(recall_cnt, (int, float)):
                rc = int(recall_cnt)
                recalled_counts.append(rc)
                if rc > 0:
                    hits_count += 1

            pt = telem.get("prompt_tokens")
            ct = telem.get("completion_tokens")
            tt = telem.get("total_tokens")
            if isinstance(tt, (int, float)) and tt > 0:
                prompt_tokens += int(pt or 0)
                completion_tokens += int(ct or 0)
                total_tokens += int(tt)
                token_analyses += 1

        successful_retentions = 0
        failed_retentions = 0
        pending_retentions = 0
        verified_feedback_incidents = set()

        for row in fb_rows:
            is_verified_ok = bool(row["is_verified"]) and str(row["resolution_outcome"]) == "successful"
            if is_verified_ok:
                inc_id = str(row["incident_id"])
                verified_feedback_incidents.add(inc_id)
                _trend_bucket(str(row["verification_timestamp"] or row["created_at"]))["verified_feedback_count"] += 1

            ret_status = str(row["hindsight_retention_status"] or "")
            if ret_status in ("retained", "already_retained_idempotent") or bool(row["hindsight_retained"]):
                successful_retentions += 1
                _trend_bucket(str(row["created_at"]))["retained_learning_count"] += 1
            elif ret_status in ("failed", "failed_retryable"):
                failed_retentions += 1
            else:
                pending_retentions += 1

        for row in inc_rows:
            inc_id = str(row["id"])
            if inc_id in verified_feedback_incidents and str(row["lifecycle_stage"]) != "verified":
                svc = str(row["service"])
                if svc in service_map:
                    service_map[svc]["verified_count"] += 1

        verified_resolutions = len(verified_incident_ids | verified_feedback_incidents)
        total_inv = len(inv_rows)

        latency_metrics = AnalyticsLatencyMetrics(
            avg_analysis_latency_ms=round(sum(all_latencies) / len(all_latencies), 1) if all_latencies else None,
            avg_cold_start_latency_ms=round(sum(cold_latencies) / len(cold_latencies), 1) if cold_latencies else None,
            avg_memory_enabled_latency_ms=round(sum(mem_latencies) / len(mem_latencies), 1) if mem_latencies else None,
            min_latency_ms=min(all_latencies) if all_latencies else None,
            max_latency_ms=max(all_latencies) if all_latencies else None,
        )

        memory_util = AnalyticsMemoryUtilization(
            total_investigations=total_inv,
            memory_enabled_investigations=memory_enabled_count,
            cold_start_investigations=cold_start_count,
            memory_enabled_rate=round(memory_enabled_count / total_inv, 4) if total_inv else 0.0,
            avg_memories_retrieved=round(sum(recalled_counts) / len(recalled_counts), 2) if recalled_counts else 0.0,
            investigations_with_memory_hits=hits_count,
            memory_hit_rate=round(hits_count / memory_enabled_count, 4) if memory_enabled_count else 0.0,
            successful_memory_retentions=successful_retentions,
            failed_memory_retentions=failed_retentions,
            pending_memory_retentions=pending_retentions,
        )

        token_usage = AnalyticsTokenUsage(
            total_prompt_tokens=prompt_tokens,
            total_completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            avg_tokens_per_analysis=round(total_tokens / token_analyses, 1) if token_analyses else 0.0,
        )

        top_services = [
            AnalyticsServiceBreakdown(
                service=svc,
                incident_count=counts["incident_count"],
                verified_count=counts["verified_count"],
            )
            for svc, counts in sorted(
                service_map.items(),
                key=lambda item: (-item[1]["incident_count"], item[0]),
            )
        ]

        trends = [
            AnalyticsTrendPoint(
                date=day,
                incidents_created=vals["incidents_created"],
                investigations_run=vals["investigations_run"],
                verified_feedback_count=vals["verified_feedback_count"],
                retained_learning_count=vals["retained_learning_count"],
            )
            for day, vals in sorted(trends_map.items())
            if day != "unknown"
        ]

        return AnalyticsResponse(
            generated_at=_utc_now_iso(),
            total_incidents=len(inc_rows),
            verified_resolutions=verified_resolutions,
            total_feedback_submissions=len(fb_rows),
            total_runbooks=total_runbooks,
            severity_distribution=severity_dist,
            lifecycle_distribution=lifecycle_dist,
            status_distribution=status_dist,
            category_distribution=category_dist,
            latency_metrics=latency_metrics,
            memory_utilization=memory_util,
            token_usage=token_usage,
            top_services=top_services,
            trends=trends,
        )
