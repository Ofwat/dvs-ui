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
from web.audit_log import cleanup_stale_audit_exports, register_audit_routes, upload_diagnostics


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

    def test_application_api_also_redacts_sensitive_details_and_ignores_unknown_fields(self):
        sensitive = self.audit.record(AuditEvent(
            event_type="control_change", target_id="submission-id", target_type="input:text",
            input_value="aaaa-bbbb-cccc-1234", error_message="Contact person@example.test",
        ))
        unknown = self.audit.record(AuditEvent(
            event_type="control_change", target_id="unknown-control", target_type="input:text",
            input_value="must not be stored",
        ))
        self.assertEqual(sensitive.input_value, "[redacted]")
        self.assertEqual(sensitive.error_message, "Contact [email redacted]")
        self.assertEqual(unknown.input_value, "")

        ordinary = self.audit.record(AuditEvent(
            event_type="control_change", target_id="admin-process-name", target_type="input:text",
            input_value="password=example-value",
        ))
        self.assertEqual(ordinary.input_value, "password=[credential redacted]")

    def test_submission_ids_are_redacted_from_new_and_legacy_log_paths_and_admin_references(self):
        submission_id = "6b8568e1-f710-4678-bd64-0e48e5d9d7d2"
        newly_recorded = self.audit.record(AuditEvent(
            event_type="admin_change",
            page_path=f"/admin/submissions/{submission_id}",
            correlation_id=submission_id,
            error_message=f"Unable to update submission {submission_id}",
        ))
        self.assertEqual(newly_recorded.page_path, "/admin/submissions/[redacted]")
        self.assertEqual(newly_recorded.correlation_id, "[redacted]")
        self.assertEqual(newly_recorded.error_message, "Unable to update submission [submission ID redacted]")

        legacy = AuditEvent(
            event_type="admin_change",
            page_path=f"/admin/submissions/{submission_id}",
            correlation_id=submission_id,
            occurred_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f"),
        )
        self.repository.append(legacy)
        page = self.audit.list_events(actor_role="admin")
        self.assertEqual(page.total, 2)
        self.assertTrue(all(submission_id not in event.page_path for event in page.events))
        self.assertTrue(all(submission_id not in event.correlation_id for event in page.events))
        self.assertTrue(all(submission_id not in event.error_message for event in page.events))
        exported = tuple(self.audit.iter_events(actor_role="admin"))
        self.assertTrue(all(submission_id not in event.page_path for event in exported))
        self.assertTrue(all(submission_id not in event.correlation_id for event in exported))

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

    def test_existing_sqlite_logs_gain_interaction_detail_columns(self):
        for column in ("target_label", "input_value", "error_message"):
            self.repository._connection.execute(f"ALTER TABLE audit_events DROP COLUMN {column}")
        self.repository._connection.close()
        self.repository = SQLiteAuditLogRepository(self.database_path)
        self.audit = AuditLogApplication(self.repository)
        self.audit.record(AuditEvent(event_type="click", target_id="submit", target_label="Continue"))
        stored = self.audit.list_events(actor_role="admin").events[0]
        self.assertEqual(stored.target_label, "Continue")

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

    def test_stale_parquet_exports_are_removed_without_touching_recent_files(self):
        now = datetime.now(timezone.utc).timestamp()
        stale = Path(self.temp_dir.name) / "validation-service-logs-stale.parquet"
        recent = Path(self.temp_dir.name) / "validation-service-logs-recent.parquet"
        unrelated = Path(self.temp_dir.name) / "another-service-stale.parquet"
        for path in (stale, recent, unrelated):
            path.write_bytes(b"temporary export")
        import os
        os.utime(stale, (now - 7200, now - 7200))
        os.utime(unrelated, (now - 7200, now - 7200))

        cleanup_stale_audit_exports(self.temp_dir.name, now=now)

        self.assertFalse(stale.exists())
        self.assertTrue(recent.exists())
        self.assertTrue(unrelated.exists())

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
            "event_type": "click", "page_path": "/basic-validation?token=must-not-be-recorded", "target_id": "submit", "target_type": "button", "target_label": "Start validation",
            "actor_email": "forged@example.test", "file_sha256": "f" * 64,
        }, headers=headers, base_url="http://localhost")
        second = client.post("/audit/interaction", json={
            "event_type": "control_change", "target_id": "file", "target_type": "input:file",
            "filename": "candidate.xlsx", "file_size_bytes": 20,
        }, headers=headers, base_url="http://localhost")
        third = client.post("/audit/interaction", json={
            "event_type": "control_change", "target_id": "new-process-name", "target_type": "input:text",
            "input_value": "Annual Performance Review", "target_label": "Process name",
        }, headers=headers, base_url="http://localhost")
        fourth = client.post("/audit/interaction", json={
            "event_type": "user_error_displayed", "target_id": "error-summary", "target_type": "div",
            "error_message": "Enter a valid submission ID.",
        }, headers=headers, base_url="http://localhost")
        self.assertEqual((first.status_code, second.status_code, third.status_code, fourth.status_code), (202, 202, 202, 202))
        page = self.audit.list_events(actor_role="admin")
        events = {(event.event_type, event.target_id): event for event in page.events}
        click = events[("click", "submit")]
        upload = events[("control_change", "file")]
        text_entry = events[("control_change", "new-process-name")]
        error = events[("user_error_displayed", "error-summary")]
        self.assertEqual(click.actor_email, "actual@example.test")
        self.assertEqual(click.target_label, "Start validation")
        self.assertEqual(click.page_path, "/basic-validation")
        self.assertNotEqual(click.actor_email, "forged@example.test")
        self.assertEqual(upload.filename, "candidate.xlsx")
        self.assertEqual(upload.file_size_bytes, 20)
        self.assertEqual(click.session_id, upload.session_id)
        self.assertEqual(click.application_version, "v-test")
        self.assertEqual(upload.application_version, "v-test")
        self.assertFalse(upload.file_sha256)
        self.assertEqual(text_entry.input_value, "Annual Performance Review")
        self.assertEqual(text_entry.target_label, "Process name")
        self.assertEqual(error.error_message, "Enter a valid submission ID.")

    def test_interaction_route_redacts_sensitive_and_unapproved_field_values(self):
        app = Flask(__name__)
        app.secret_key = "test-only"
        app.extensions["audit_log_api"] = self.audit
        register_audit_routes(app)
        client = app.test_client()
        headers = {"Origin": "http://localhost"}
        events = [
            {"event_type": "control_change", "target_id": "new-process-name", "target_type": "input:text", "input_value": "contact person@example.test"},
            {"event_type": "control_change", "target_id": "submission-id", "target_type": "input:text", "input_value": "aaaa-bbbb-cccc-1234"},
            {"event_type": "control_change", "target_id": "unknown-control", "target_type": "input:text", "input_value": "unapproved value"},
            {"event_type": "user_error_displayed", "error_message": "Sign in as person@example.test using Bearer eyJabcdefghijklmno1234567890"},
        ]
        for payload in events:
            self.assertEqual(client.post("/audit/interaction", json=payload, headers=headers, base_url="http://localhost").status_code, 202)
        stored = {(event.event_type, event.target_id): event for event in self.audit.list_events(actor_role="admin").events}
        self.assertEqual(stored[("user_error_displayed", "")].error_message, "Sign in as [email redacted] using [credential redacted]")
        self.assertEqual(stored[("control_change", "submission-id")].input_value, "[redacted]")
        self.assertEqual(stored[("control_change", "unknown-control")].input_value, "")
        self.assertEqual(stored[("control_change", "new-process-name")].input_value, "contact [email redacted]")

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

    def test_interaction_route_rejects_malformed_event_and_origin_without_server_error(self):
        app = Flask(__name__)
        app.secret_key = "test-only"
        app.extensions["audit_log_api"] = self.audit
        register_audit_routes(app)
        client = app.test_client()

        malformed_event = client.post(
            "/audit/interaction",
            json={"event_type": ["click"]},
            headers={"Origin": "http://localhost"},
            base_url="http://localhost",
        )
        malformed_origin = client.post(
            "/audit/interaction",
            json={"event_type": "click"},
            headers={"Origin": "http://["},
            base_url="http://localhost",
        )

        self.assertEqual(malformed_event.status_code, 400)
        self.assertEqual(malformed_origin.status_code, 400)
        self.assertEqual(self.audit.list_events(actor_role="admin").total, 0)

    def test_interaction_route_ignores_malformed_page_and_referrer_urls(self):
        app = Flask(__name__)
        app.secret_key = "test-only"
        app.extensions["audit_log_api"] = self.audit
        register_audit_routes(app)
        client = app.test_client()

        response = client.post(
            "/audit/interaction",
            json={"event_type": "click", "page_path": "http://["},
            headers={"Origin": "http://localhost", "Referer": "http://["},
            base_url="http://localhost",
        )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.audit.list_events(actor_role="admin").events[0].page_path, "")

    def test_audit_normalization_rejects_unhashable_event_type_cleanly(self):
        with self.assertRaisesRegex(ValueError, "Unrecognised audit event"):
            self.audit.record(AuditEvent(event_type=[]))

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
        self.audit.record(AuditEvent(
            event_type="control_change", target_id="admin-process-name", target_label="Process name",
            target_type="input:text", input_value="Annual review",
        ))
        self.audit.record(AuditEvent(
            event_type="user_error_displayed", target_id="error-summary",
            error_message="Enter a valid period.",
        ))
        page = build_audit_logs_page(self.audit.list_events(actor_role="admin"))
        serialized = json.dumps(page.to_plotly_json(), default=str)
        self.assertIn("Activity logs", serialized)
        self.assertIn("SHA-256", serialized)
        self.assertIn("Email addresses entered in fields", serialized)
        self.assertIn("User column identifies the signed-in account", serialized)
        self.assertIn("Entered: Annual review", serialized)
        self.assertIn("Shown to user: Enter a valid period.", serialized)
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
