import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import streamlit as st

from errors import DatabaseError
from models import ExpenseDraft, ExpenseExtraction
import chat_flow
import storage


class SaveRetryTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "expenses.db"
        self.patches = [
            patch("config.DATABASE_PATH", self.db_path),
            patch("chat_flow.GOOGLE_API_KEY", "test-key"),
        ]
        for p in self.patches:
            p.start()
        storage.initialize_database()
        st.session_state.clear()
        st.session_state.chat_messages = []
        st.session_state.held_submission = None
        st.session_state.held_clarification = None
        st.session_state.technician_id = "tech-1"

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tempdir.cleanup()

    def test_db_save_failure_then_retry_saves_once(self):
        extraction = ExpenseExtraction(
            expenses=[
                ExpenseDraft(
                    amount="80",
                    amount_status="clear",
                    amount_evidence="80",
                    currency="EGP",
                    category="other",
                    description="Taxi fare",
                    merchant=None,
                    expense_date=None,
                )
            ],
            message="ok",
        )

        real_complete = storage.complete_submission
        calls = {"count": 0}

        def flaky_complete(submission_id, drafts):
            calls["count"] += 1
            if calls["count"] == 1:
                raise DatabaseError("SQLite operation failed.")
            return real_complete(submission_id, drafts)

        with patch("chat_flow.extract_expenses", return_value=extraction) as extract_mock, patch(
            "chat_flow.flush_traces"
        ), patch("chat_flow.complete_submission", side_effect=flaky_complete):
            ok = chat_flow.process_turn("Taxi 80 EGP", [], "tech-1", action="new_expense")

        self.assertFalse(ok)
        self.assertIsNotNone(st.session_state.held_submission)
        self.assertEqual(st.session_state.held_submission["stage"], "save")
        self.assertEqual(len(storage.list_expenses()), 0)

        with patch("chat_flow.extract_expenses") as extract_mock2, patch("chat_flow.flush_traces"):
            retried = chat_flow.retry_held_submission("tech-1")

        self.assertTrue(retried)
        extract_mock2.assert_not_called()
        rows = storage.list_expenses()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "saved")
        self.assertEqual(str(rows[0]["amount"]), "80")

        submissions = storage.list_submissions()
        self.assertEqual(len(submissions), 1)
        self.assertEqual(submissions[0]["status"], "completed")


if __name__ == "__main__":
    unittest.main()
