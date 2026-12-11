from __future__ import annotations

import base64
import hashlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import Flask
import pyarrow.parquet as parquet

from application.audit_log import AuditEvent, AuditLogApplication
from pages.audit_logs import _event_details, build_audit_logs_page
from services.identity.models import Principal
from services.sqlite_audit_log import SQLiteAuditLogRepository
from web.audit_log import register_audit_routes, upload_diagnostics


class AuditLogTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "audit.sqlite3"
        self.repository = SQLiteAuditLogRepository(self.database_path)
        self.audit = AuditLogApplication(self.repository)

    def tearDown(self):
        self.repository._connection.close()
        self.temp_dir.cleanup()

    def test_records_normalized_event_and_lists_only_allowlisted_diagnostics(self):
        event = self.audit.record(AuditEvent(
            event_type="validation_completed",
            actor_id="tenant:user",
            actor_email="person@example.test",
            session_id="a" * 32,
            page_path="/basic-validation?private=secret#fragment",
            target_id="basic-validation-start",
            target_type="button",
            filename="C:\\private\\final.xlsx",
            file_size_bytes=1234,
            file_sha256="a" * 64,
            status="failed",
            checks_selected=("formula_difference", "unknown"),
            error_counts={"formula_difference": 3, "unknown": 8, "formula_error": -1},
            correlation_id="job-123",
            user_agent="Browser/1.0",
            application_version="v0.3.1",
        ))
        page = self.audit.list_events(actor_role="admin")
        self.assertEqual(page.total, 1)
        stored = page.events[0]
        self.assertEqual(stored.page_path, "/basic-validation")
        self.assertEqual(stored.filename, "final.xlsx")
        self.assertEqual(stored.file_size_bytes, 1234)
        self.assertEqual(stored.file_sha256, "a" * 64)
        self.assertEqual(stored.checks_selected, ("formula_difference",))
        self.assertEqual(dict(stored.error_counts), {"formula_difference": 3})
        self.assertEqual(stored.actor_email, "person@example.test")
        self.assertEqual(stored.application_version, "v0.3.1")
        self.assertIn("Application version: v0.3.1", _event_details(stored))
        self.assertEqual(event.event_id, stored.event_id)

    def test_log_storage_survives_repository_recreation(self):
        self.audit.record(AuditEvent(event_type="page_view", page_path="/"))
        reopened = SQLiteAuditLogRepository(self.database_path)
        try:
            self.assertEqual(reopened.list_page(1, 20).total, 1)
        finally:
            reopened._connection.close()

    def test_existing_sqlite_logs_gain_application_version_column(self):
        self.repository._connection.execute("ALTER TABLE audit_events DROP COLUMN application_version")
        self.repository._connection.close()
        self.repository = SQLiteAuditLogRepository(self.database_path)
        self.audit = AuditLogApplication(self.repository)

        stored = self.audit.record(AuditEvent(event_type="page_view", application_version="v2.0.0"))
        page = self.audit.list_events(actor_role="admin")

        self.assertEqual(page.events[0].application_version, "v2.0.0")
        self.assertEqual(stored.application_version, "v2.0.0")

    def test_retention_removes_events_older_than_30_days(self):
        self.audit.record(AuditEvent(event_type="page_view", page_path="/"))
        with self.repository._connection:
            self.repository._connection.execute(
                "UPDATE audit_events SET occurred_at=datetime('now','-31 days')"
            )
        self.assertEqual(self.audit.list_events(actor_role="admin").total, 0)

    def test_pagination_is_bounded_and_clamps_page_to_last_page(self):
        for number in range(65):
            self.audit.record(AuditEvent(event_type="click", target_id=f"button-{number}"))
        page = self.audit.list_events(actor_role="admin", page=999, page_size=10_000)
        self.assertEqual(page.page_size, 50)
        self.assertEqual(page.page, 2)
        self.assertEqual(len(page.events), 15)
        self.assertEqual(page.page_count, 2)

    def test_log_queries_filter_by_preset_and_default_to_last_seven_days(self):
        now = datetime.now(timezone.utc)
        self.audit.record(AuditEvent(
            event_type="page_view",
            target_id="recent",
            occurred_at=now.strftime("%Y-%m-%d %H:%M:%S.%f"),
        ))
        self.audit.record(AuditEvent(
            event_type="page_view",
            target_id="old",
            occurred_at=(now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S.%f"),
        ))
        self.audit.record(AuditEvent(
            event_type="page_view",
            target_id="very-old",
            occurred_at=(now - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S.%f"),
        ))

        default_page = self.audit.list_events(actor_role="admin")
        daily_page = self.audit.list_events(actor_role="admin", range_key="24h")
        invalid_range_page = self.audit.list_events(actor_role="admin", range_key="unknown")

        self.assertEqual(default_page.range_key, "7d")
        self.assertEqual({event.target_id for event in default_page.events}, {"recent", "old"})
        self.assertEqual(daily_page.range_key, "24h")
        self.assertEqual({event.target_id for event in daily_page.events}, {"recent"})
        self.assertEqual(invalid_range_page.range_key, "7d")

    def test_event_export_iterator_is_admin_only_and_streams_the_selected_range(self):
        now = datetime.now(timezone.utc)
        self.audit.record(AuditEvent(event_type="click", target_id="recent", occurred_at=now.strftime("%Y-%m-%d %H:%M:%S.%f")))
        self.audit.record(AuditEvent(event_type="click", target_id="old", occurred_at=(now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S.%f")))
        self.assertEqual([event.target_id for event in self.audit.iter_events(actor_role="admin", range_key="24h")], ["recent"])
        with self.assertRaises(PermissionError):
            self.audit.iter_events(actor_role="user", range_key="24h")

    def test_non_admin_cannot_list_events(self):
        with self.assertRaises(PermissionError):
            self.audit.list_events(actor_role="user")

    def test_upload_diagnostics_hashes_incoming_file_bytes(self):
        contents = b"workbook bytes for audit hash"
        data_uri = "data:application/octet-stream;base64," + base64.b64encode(contents).decode("ascii")
        filename, size, digest = upload_diagnostics(data_uri, "folder\\candidate.xlsx")
        self.assertEqual(filename, "candidate.xlsx")
        self.assertEqual(size, len(contents))
        self.assertEqual(digest, hashlib.sha256(contents).hexdigest())

    def test_invalid_base64_has_no_size_or_digest(self):
        self.assertEqual(upload_diagnostics("data:x;base64,not valid!", "candidate.xlsx"), ("candidate.xlsx", None, ""))

    def test_interaction_route_uses_trusted_identity_and_reuses_server_session_id(self):
        app = Flask(__name__)
        app.secret_key = "test-only"
        app.config["APPLICATION_VERSION"] = "v-test"
        self.audit.record(AuditEvent(event_type="page_view"))
        app.extensions["audit_log_api"] = self.audit
        register_audit_routes(app)
        client = app.test_client()
        with client.session_transaction() as session:
            session["identity_principal"] = Principal(
                "tenant", "actual-user", "actual@example.test", "Person", "Org", "admin", "local"
            ).to_session()
        headers = {"Origin": "http://localhost", "Referer": "http://localhost/basic-validation?token=must-not-be-recorded"}
        first = client.post("/audit/interaction", json={
            "event_type": "click", "page_path": "/basic-validation?token=must-not-be-recorded", "target_id": "submit", "target_type": "button",
            "actor_email": "forged@example.test", "file_sha256": "f" * 64,
        }, headers=headers, base_url="http://localhost")
        second = client.post("/audit/interaction", json={
            "event_type": "control_change", "target_id": "file", "target_type": "input:file",
            "filename": "candidate.xlsx", "file_size_bytes": 20,
        }, headers=headers, base_url="http://localhost")
        self.assertEqual((first.status_code, second.status_code), (202, 202))
        page = self.audit.list_events(actor_role="admin")
        events = {event.event_type: event for event in page.events}
        self.assertEqual(events["click"].actor_email, "actual@example.test")
        self.assertEqual(events["click"].page_path, "/basic-validation")
        self.assertNotEqual(events["click"].actor_email, "forged@example.test")
        self.assertEqual(events["control_change"].filename, "candidate.xlsx")
        self.assertEqual(events["control_change"].file_size_bytes, 20)
        self.assertEqual(events["click"].session_id, events["control_change"].session_id)
        self.assertEqual(events["click"].application_version, "v-test")
        self.assertEqual(events["control_change"].application_version, "v-test")
        self.assertFalse(events["control_change"].file_sha256)

    def test_interaction_route_rejects_cross_origin_and_service_events(self):
        app = Flask(__name__)
        app.secret_key = "test-only"
        app.extensions["audit_log_api"] = self.audit
        register_audit_routes(app)
        client = app.test_client()
        cross_origin = client.post("/audit/interaction", json={"event_type": "click"}, headers={"Origin": "https://evil.example"}, base_url="http://localhost")
        forged_event = client.post("/audit/interaction", json={"event_type": "validation_completed"}, headers={"Origin": "http://localhost"}, base_url="http://localhost")
        self.assertEqual(cross_origin.status_code, 400)
        self.assertEqual(forged_event.status_code, 400)
        self.assertEqual(self.audit.list_events(actor_role="admin").total, 0)

    def test_parquet_export_is_admin_only_and_contains_only_the_selected_period(self):
        app = Flask(__name__)
        app.secret_key = "test-only"
        app.config["APPLICATION_VERSION"] = "v-test-export"
        app.extensions["audit_log_api"] = self.audit
        register_audit_routes(app)
        client = app.test_client()
        denied = client.get("/developer/logs/export?range=24h")
        self.assertEqual(denied.status_code, 403)
        with client.session_transaction() as session:
            session["identity_principal"] = Principal(
                "tenant", "admin", "admin@ofwat.gov.uk", "Admin", "Ofwat", "admin", "local"
            ).to_session()
        now = datetime.now(timezone.utc)
        self.audit.record(AuditEvent(
            event_type="page_view", target_id="recent",
            occurred_at=now.strftime("%Y-%m-%d %H:%M:%S.%f"),
            application_version="v-test-export",
        ))
        self.audit.record(AuditEvent(event_type="page_view", target_id="old", occurred_at=(now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S.%f")))

        response = client.get("/developer/logs/export?range=24h")
        table = parquet.read_table(io.BytesIO(response.data))

        self.assertEqual(response.status_code, 200)
        self.assertIn("filename=validation-service-activity-logs-24h.parquet", response.headers["Content-Disposition"])
        self.assertEqual(table.column("target_id").to_pylist(), ["recent"])
        self.assertEqual(table.column("application_version").to_pylist(), ["v-test-export"])
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        response.close()

    def test_local_parquet_export_does_not_require_sign_in(self):
        app = Flask(__name__)
        app.secret_key = "test-only"
        app.config["APP_ENV"] = "local"
        app.extensions["audit_log_api"] = self.audit
        register_audit_routes(app)
        self.audit.record(AuditEvent(event_type="page_view", target_id="local-event"))

        response = app.test_client().get("/developer/logs/export?range=24h")
        table = parquet.read_table(io.BytesIO(response.data))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(table.column("target_id").to_pylist(), ["local-event"])
        response.close()

    def test_logs_page_uses_shared_pagination_and_does_not_expose_workbook_contents(self):
        self.audit.record(AuditEvent(event_type="validation_completed", filename="final.xlsx", file_sha256="a" * 64))
        page = build_audit_logs_page(self.audit.list_events(actor_role="admin"))
        serialized = json.dumps(page.to_plotly_json(), default=str)
        self.assertIn("Activity logs", serialized)
        self.assertIn("SHA-256", serialized)
        self.assertNotIn("workbook bytes", serialized)

    def test_logs_page_paginates_using_the_shared_navigation_component(self):
        for number in range(55):
            self.audit.record(AuditEvent(event_type="click", target_id=f"link:/route-{number}"))
        page = build_audit_logs_page(self.audit.list_events(actor_role="admin"))
        serialized = json.dumps(page.to_plotly_json(), default=str)
        self.assertIn("govuk-pagination", serialized)
        self.assertIn("/developer/logs?page=2", serialized)

    def test_logs_page_has_default_range_picker_and_parquet_download(self):
        page = build_audit_logs_page(self.audit.list_events(actor_role="admin"))
        serialized = json.dumps(page.to_plotly_json(), default=str)
        self.assertIn("Time range", serialized)
        self.assertIn("selected=True", serialized)
        self.assertIn("7d", serialized)
        self.assertIn("Last 24 hours", serialized)
        self.assertIn("Last 30 days", serialized)
        self.assertIn("Download logs as Parquet", serialized)
        self.assertIn("/developer/logs/export?range=7d", serialized)


if __name__ == "__main__":
    unittest.main()
