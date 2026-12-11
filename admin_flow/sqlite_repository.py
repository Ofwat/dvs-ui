"""Local SQLite adapter for administrator submission configuration.

Templates and rules are stored as private SQLite BLOBs; callers use only opaque
submission/company identifiers and typed models.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from threading import RLock
from uuid import uuid4

from .models import AdminConflict, CompanyConfig, SubmissionConfig, SubmissionDraft


class SQLiteAdminConfigurationRepository:
    def __init__(self, database_path: str | Path = ":memory:"):
        self._path = str(database_path)
        self._lock = RLock()
        if self._path != ":memory:":
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self._path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._initialize()

    def _initialize(self):
        with self._lock, self._connection:
            self._connection.executescript("""
                CREATE TABLE IF NOT EXISTS submissions (
                    id TEXT PRIMARY KEY, process_name TEXT NOT NULL, period TEXT NOT NULL,
                    status TEXT NOT NULL, rules_filename TEXT NOT NULL, rules_contents BLOB NOT NULL,
                    selected_checks TEXT NOT NULL, version INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS companies (
                    id TEXT PRIMARY KEY, submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
                    name TEXT NOT NULL, email_pattern TEXT NOT NULL, template_filename TEXT NOT NULL,
                    template_contents BLOB NOT NULL, last_login TEXT, modified_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS drafts (
                    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, process_name TEXT NOT NULL DEFAULT '',
                    period TEXT NOT NULL DEFAULT '', rules_filename TEXT NOT NULL DEFAULT '', rules_contents BLOB,
                    selected_checks TEXT NOT NULL DEFAULT '[]', version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS draft_companies (
                    id TEXT PRIMARY KEY, draft_id TEXT NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
                    name TEXT NOT NULL, email_pattern TEXT NOT NULL, template_filename TEXT NOT NULL,
                    template_contents BLOB NOT NULL, last_login TEXT, modified_at TEXT
                );
                CREATE TABLE IF NOT EXISTS create_requests (
                    idempotency_key TEXT PRIMARY KEY, submission_id TEXT NOT NULL REFERENCES submissions(id),
                    owner_id TEXT NOT NULL DEFAULT '', draft_id TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS admin_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id TEXT NOT NULL, action TEXT NOT NULL,
                    resource_id TEXT NOT NULL, details TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)
            self._connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_companies_name ON companies(submission_id, lower(name))")
            self._connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_companies_email ON companies(submission_id, lower(email_pattern))")
            self._connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_draft_companies_name ON draft_companies(draft_id, lower(name))")
            self._connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_draft_companies_email ON draft_companies(draft_id, lower(email_pattern))")
            for column_name, column_type in (("last_login", "TEXT"), ("modified_at", "TEXT")):
                columns = {row["name"] for row in self._connection.execute("PRAGMA table_info(draft_companies)")}
                if column_name not in columns:
                    self._connection.execute(f"ALTER TABLE draft_companies ADD COLUMN {column_name} {column_type}")
            request_columns = {row["name"] for row in self._connection.execute("PRAGMA table_info(create_requests)")}
            for column_name in ("owner_id", "draft_id"):
                if column_name not in request_columns:
                    self._connection.execute(f"ALTER TABLE create_requests ADD COLUMN {column_name} TEXT NOT NULL DEFAULT ''")
            self._prune_audit()

    def _prune_audit(self):
        self._connection.execute("DELETE FROM admin_audit WHERE created_at < datetime('now', '-30 days')")

    def _companies(self, table: str, parent_column: str, parent_id: str) -> tuple[CompanyConfig, ...]:
        rows = self._connection.execute(
            f"SELECT id,name,email_pattern,template_filename,last_login,modified_at FROM {table} WHERE {parent_column}=? ORDER BY rowid",
            (parent_id,),
        ).fetchall()
        return tuple(CompanyConfig(row["id"], row["name"], row["email_pattern"], row["template_filename"], row["last_login"], row["modified_at"]) for row in rows)

    def _submission(self, submission_id: str):
        row = self._connection.execute("SELECT * FROM submissions WHERE id=?", (submission_id,)).fetchone()
        if row is None:
            return None
        return SubmissionConfig(row["id"], row["process_name"], row["period"], row["status"], row["rules_filename"], tuple(json.loads(row["selected_checks"])), row["version"], self._companies("companies", "submission_id", submission_id), row["created_at"])

    def _draft(self, draft_id: str):
        row = self._connection.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
        if row is None:
            return None
        return SubmissionDraft(row["id"], row["process_name"], row["period"], row["rules_filename"], row["rules_contents"] is not None, tuple(json.loads(row["selected_checks"])), row["version"], self._companies("draft_companies", "draft_id", draft_id))

    def _draft_row(self, owner_id: str, draft_id: str, version: int):
        self._discard_expired_drafts()
        row = self._connection.execute("SELECT version FROM drafts WHERE id=? AND owner_id=?", (draft_id, owner_id)).fetchone()
        if row is None:
            raise KeyError("Draft not found")
        if row["version"] != version:
            raise AdminConflict("This draft changed. Reload it before saving.")

    def _submission_row(self, submission_id: str, version: int):
        row = self._connection.execute("SELECT version FROM submissions WHERE id=?", (submission_id,)).fetchone()
        if row is None:
            raise KeyError("Submission not found")
        if row["version"] != version:
            raise AdminConflict("This submission changed. Reload it before saving.")

    def _update_draft_versioned(self, owner_id: str, draft_id: str, version: int, statement: str, values: tuple):
        self._discard_expired_drafts()
        cursor = self._connection.execute(statement, (*values, draft_id, owner_id, version))
        if cursor.rowcount == 1:
            return
        self._draft_row(owner_id, draft_id, version)
        raise AdminConflict("This draft changed. Reload it before saving.")

    def _increment_submission_version(self, submission_id: str, version: int):
        cursor = self._connection.execute("UPDATE submissions SET version=version+1 WHERE id=? AND version=?", (submission_id, version))
        if cursor.rowcount == 1:
            return
        self._submission_row(submission_id, version)
        raise AdminConflict("This submission changed. Reload it before saving.")

    def _audit(self, actor_id: str, action: str, resource_id: str, details: str = ""):
        self._prune_audit()
        self._connection.execute("INSERT INTO admin_audit(actor_id,action,resource_id,details) VALUES(?,?,?,?)", (actor_id, action, resource_id, details))

    def _discard_expired_drafts(self):
        self._connection.execute("DELETE FROM drafts WHERE created_at < datetime('now', '-1 hour')")

    def list_submissions(self):
        with self._lock:
            rows = self._connection.execute("SELECT id FROM submissions ORDER BY created_at DESC, id").fetchall()
            return tuple(self._submission(row["id"]) for row in rows)

    def get_submission(self, submission_id: str):
        with self._lock:
            return self._submission(submission_id)

    def create_draft(self, owner_id: str):
        draft_id = str(uuid4())
        with self._lock, self._connection:
            self._prune_audit()
            self._discard_expired_drafts()
            self._connection.execute("INSERT INTO drafts(id,owner_id) VALUES(?,?)", (draft_id, owner_id))
            return self._draft(draft_id)

    def get_draft(self, owner_id: str, draft_id: str):
        with self._lock, self._connection:
            self._discard_expired_drafts()
            row = self._connection.execute("SELECT 1 FROM drafts WHERE id=? AND owner_id=?", (draft_id, owner_id)).fetchone()
            return self._draft(draft_id) if row else None

    def update_draft_details(self, owner_id: str, draft_id: str, version: int, process_name: str, period: str):
        with self._lock, self._connection:
            self._update_draft_versioned(owner_id, draft_id, version,
                "UPDATE drafts SET process_name=?,period=?,created_at=CURRENT_TIMESTAMP,version=version+1 WHERE id=? AND owner_id=? AND version=?",
                (process_name, period))
            self._audit(owner_id, "draft.details_saved", draft_id)
            return self._draft(draft_id)

    def save_draft_rules(self, owner_id: str, draft_id: str, version: int, filename: str | None, contents: bytes | None):
        with self._lock, self._connection:
            self._update_draft_versioned(owner_id, draft_id, version,
                "UPDATE drafts SET rules_filename=?,rules_contents=?,created_at=CURRENT_TIMESTAMP,version=version+1 WHERE id=? AND owner_id=? AND version=?",
                (filename or "", sqlite3.Binary(contents) if contents else None))
            self._audit(owner_id, "draft.rules_staged", draft_id)
            return self._draft(draft_id)

    def complete_draft_rules_step(self, owner_id: str, draft_id: str, version: int):
        with self._lock, self._connection:
            self._update_draft_versioned(owner_id, draft_id, version,
                "UPDATE drafts SET created_at=CURRENT_TIMESTAMP,version=version+1 WHERE id=? AND owner_id=? AND version=?",
                ())
            self._audit(owner_id, "draft.rules_step_completed", draft_id)
            return self._draft(draft_id)

    def save_draft_checks(self, owner_id: str, draft_id: str, version: int, checks: tuple[str, ...]):
        with self._lock, self._connection:
            self._update_draft_versioned(owner_id, draft_id, version,
                "UPDATE drafts SET selected_checks=?,created_at=CURRENT_TIMESTAMP,version=version+1 WHERE id=? AND owner_id=? AND version=?",
                (json.dumps(checks),))
            self._audit(owner_id, "draft.checks_saved", draft_id)
            return self._draft(draft_id)

    def add_draft_company(self, owner_id: str, draft_id: str, version: int, name: str, email_pattern: str, filename: str, contents: bytes):
        with self._lock, self._connection:
            self._draft_row(owner_id, draft_id, version)
            duplicate = self._connection.execute("SELECT 1 FROM draft_companies WHERE draft_id=? AND (lower(name)=lower(?) OR lower(email_pattern)=lower(?))", (draft_id, name, email_pattern)).fetchone()
            if duplicate:
                raise ValueError("A company with the same name or email pattern is already configured.")
            try:
                self._connection.execute("INSERT INTO draft_companies(id,draft_id,name,email_pattern,template_filename,template_contents) VALUES(?,?,?,?,?,?)", (str(uuid4()), draft_id, name, email_pattern, filename, sqlite3.Binary(contents)))
            except sqlite3.IntegrityError as exc:
                raise ValueError("A company with the same name or email pattern is already configured.") from exc
            self._update_draft_versioned(owner_id, draft_id, version,
                "UPDATE drafts SET created_at=CURRENT_TIMESTAMP,version=version+1 WHERE id=? AND owner_id=? AND version=?", ())
            self._audit(owner_id, "draft.company_added", draft_id, name)
            return self._draft(draft_id)

    def create_submission(self, owner_id: str, draft_id: str, version: int, idempotency_key: str):
        with self._lock, self._connection:
            prior = self._connection.execute("SELECT submission_id,owner_id,draft_id FROM create_requests WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            if prior:
                if prior["owner_id"] != owner_id or prior["draft_id"] != draft_id:
                    raise AdminConflict("This create request was already used.")
                return self._submission(prior["submission_id"])
            self._draft_row(owner_id, draft_id, version)
            draft = self._connection.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
            companies = self._connection.execute("SELECT * FROM draft_companies WHERE draft_id=?", (draft_id,)).fetchall()
            if not draft["process_name"] or not draft["period"] or not json.loads(draft["selected_checks"]) or not companies:
                raise ValueError("The draft is incomplete.")
            submission_id = str(uuid4())
            self._connection.execute("INSERT INTO submissions(id,process_name,period,status,rules_filename,rules_contents,selected_checks,version) VALUES(?,?,?,?,?,?,?,1)", (submission_id, draft["process_name"], draft["period"], "open", draft["rules_filename"] or "", draft["rules_contents"] or sqlite3.Binary(b""), draft["selected_checks"]))
            for company in companies:
                self._connection.execute("INSERT INTO companies(id,submission_id,name,email_pattern,template_filename,template_contents) VALUES(?,?,?,?,?,?)", (company["id"], submission_id, company["name"], company["email_pattern"], company["template_filename"], company["template_contents"]))
            self._connection.execute("INSERT INTO create_requests(idempotency_key,submission_id,owner_id,draft_id) VALUES(?,?,?,?)", (idempotency_key, submission_id, owner_id, draft_id))
            self._audit(owner_id, "submission.created", submission_id)
            self._connection.execute("DELETE FROM drafts WHERE id=?", (draft_id,))
            return self._submission(submission_id)

    def update_submission(self, actor_id: str, submission_id: str, version: int, *, process_name: str, period: str, status: str, checks: tuple[str, ...], rules: tuple[str, bytes] | None = None):
        with self._lock, self._connection:
            if rules:
                cursor = self._connection.execute("UPDATE submissions SET process_name=?,period=?,status=?,selected_checks=?,rules_filename=?,rules_contents=?,version=version+1 WHERE id=? AND version=?", (process_name, period, status, json.dumps(checks), rules[0], sqlite3.Binary(rules[1]), submission_id, version))
            else:
                cursor = self._connection.execute("UPDATE submissions SET process_name=?,period=?,status=?,selected_checks=?,version=version+1 WHERE id=? AND version=?", (process_name, period, status, json.dumps(checks), submission_id, version))
            if cursor.rowcount != 1:
                self._submission_row(submission_id, version)
            self._audit(actor_id, "submission.updated", submission_id, status)
            return self._submission(submission_id)

    def remove_submission(self, actor_id: str, submission_id: str, version: int):
        with self._lock, self._connection:
            self._submission_row(submission_id, version)
            self._connection.execute("DELETE FROM create_requests WHERE submission_id=?", (submission_id,))
            cursor = self._connection.execute("DELETE FROM submissions WHERE id=? AND version=?", (submission_id, version))
            if cursor.rowcount != 1:
                self._submission_row(submission_id, version)
            self._audit(actor_id, "submission.removed", submission_id)

    def update_company(self, actor_id: str, submission_id: str, company_id: str, version: int, *, name: str, email_pattern: str, template: tuple[str, bytes] | None = None):
        with self._lock, self._connection:
            existing = self._connection.execute("SELECT id FROM companies WHERE id=? AND submission_id=?", (company_id, submission_id)).fetchone()
            if not existing:
                raise KeyError("Company not found")
            duplicate = self._connection.execute(
                "SELECT 1 FROM companies WHERE submission_id=? AND id<>? AND (lower(name)=lower(?) OR lower(email_pattern)=lower(?))",
                (submission_id, company_id, name, email_pattern),
            ).fetchone()
            if duplicate:
                raise ValueError("A company with the same name or email pattern is already configured.")
            try:
                if template:
                    self._connection.execute("UPDATE companies SET name=?,email_pattern=?,template_filename=?,template_contents=?,modified_at=CURRENT_TIMESTAMP WHERE id=?", (name, email_pattern, template[0], sqlite3.Binary(template[1]), company_id))
                else:
                    self._connection.execute("UPDATE companies SET name=?,email_pattern=?,modified_at=CURRENT_TIMESTAMP WHERE id=?", (name, email_pattern, company_id))
            except sqlite3.IntegrityError as exc:
                raise ValueError("A company with the same name or email pattern is already configured.") from exc
            self._increment_submission_version(submission_id, version)
            self._audit(actor_id, "company.updated", company_id, submission_id)
            return self._submission(submission_id)

    def remove_company(self, actor_id: str, submission_id: str, company_id: str, version: int):
        with self._lock, self._connection:
            existing = self._connection.execute("SELECT id FROM companies WHERE id=? AND submission_id=?", (company_id, submission_id)).fetchone()
            if not existing:
                raise KeyError("Company not found")
            count = self._connection.execute("SELECT COUNT(*) FROM companies WHERE submission_id=?", (submission_id,)).fetchone()[0]
            if count <= 1:
                raise ValueError("A submission must have at least one configured company.")
            self._increment_submission_version(submission_id, version)
            cursor = self._connection.execute("DELETE FROM companies WHERE id=? AND submission_id=?", (company_id, submission_id))
            if not cursor.rowcount:
                raise KeyError("Company not found")
            self._audit(actor_id, "company.removed", company_id, submission_id)
            return self._submission(submission_id)

    def get_template(self, submission_id: str, company_id: str):
        with self._lock:
            row = self._connection.execute("SELECT template_filename,template_contents FROM companies WHERE id=? AND submission_id=?", (company_id, submission_id)).fetchone()
            if not row:
                raise KeyError("Company template not found")
            return row["template_filename"], bytes(row["template_contents"])

    def record_company_login(self, submission_id: str, company_id: str):
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE companies SET last_login=CURRENT_TIMESTAMP WHERE id=? AND submission_id=?",
                (company_id, submission_id),
            )
            if cursor.rowcount != 1:
                raise KeyError("Company not found")

    def get_rules_file(self, submission_id: str):
        with self._lock:
            row = self._connection.execute("SELECT rules_filename,rules_contents FROM submissions WHERE id=?", (submission_id,)).fetchone()
            if not row or not row["rules_filename"] or not row["rules_contents"]:
                raise KeyError("Submission not found")
            return row["rules_filename"], bytes(row["rules_contents"])

    def add_company_to_submission(self, actor_id: str, submission_id: str, version: int, name: str, email_pattern: str, filename: str, contents: bytes):
        with self._lock, self._connection:
            duplicate = self._connection.execute(
                "SELECT 1 FROM companies WHERE submission_id=? AND (lower(name)=lower(?) OR lower(email_pattern)=lower(?))",
                (submission_id, name, email_pattern),
            ).fetchone()
            if duplicate:
                raise ValueError("A company with the same name or email pattern is already configured.")
            company_id = str(uuid4())
            try:
                self._connection.execute("INSERT INTO companies(id,submission_id,name,email_pattern,template_filename,template_contents) VALUES(?,?,?,?,?,?)", (company_id, submission_id, name, email_pattern, filename, sqlite3.Binary(contents)))
            except sqlite3.IntegrityError as exc:
                raise ValueError("A company with the same name or email pattern is already configured.") from exc
            self._increment_submission_version(submission_id, version)
            self._audit(actor_id, "company.added", company_id, submission_id)
            return self._submission(submission_id)

    def discard_draft(self, owner_id: str, draft_id: str):
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM drafts WHERE id=? AND owner_id=?", (draft_id, owner_id))
            self._audit(owner_id, "draft.discarded", draft_id)

