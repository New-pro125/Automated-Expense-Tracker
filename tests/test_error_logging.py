import logging
import unittest
from unittest.mock import patch

from errors import DatabaseError, ModelTimeoutAppError
import chat_flow


class ErrorLoggingTests(unittest.TestCase):
    def test_log_error_preserves_cause_and_logs_safe_fields(self):
        original = TimeoutError("socket timed out")
        with self.assertLogs("chat_flow", level="WARNING") as logs:
            app_error = chat_flow._log_error(
                original,
                operation="extract",
                submission_id=42,
                retry_attempt=2,
            )
        self.assertIsInstance(app_error, ModelTimeoutAppError)
        self.assertIs(app_error.__cause__, original)
        joined = "\n".join(logs.output)
        self.assertIn("extract", joined)
        self.assertIn("TimeoutError", joined)
        self.assertIn("submission_id=42", joined)
        self.assertNotIn("socket timed out", joined)

    def test_log_error_reports_sqlite_cause_name(self):
        cause = Exception("db locked")
        cause.sqlite_errorname = "SQLITE_BUSY"  # type: ignore[attr-defined]
        err = DatabaseError("SQLite operation failed.")
        err.__cause__ = cause
        with self.assertLogs("chat_flow", level="WARNING") as logs:
            chat_flow._log_error(err, operation="list_pending")
        joined = "\n".join(logs.output)
        self.assertIn("DatabaseError", joined)
        self.assertIn("SQLITE_BUSY", joined)
        self.assertNotIn("db locked", joined)


if __name__ == "__main__":
    unittest.main()
