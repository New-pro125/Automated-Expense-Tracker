import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import streamlit as st

from errors import InvalidSubmissionStateError
from models import ExpenseDraft
import chat_flow


class ChatFlowErrorTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "expenses.db"
        self.db_patch = patch("config.DATABASE_PATH", self.db_path)
        self.db_patch.start()
        st.session_state.clear()
        st.session_state.chat_messages = []
        st.session_state.held_submission = None
        st.session_state.held_clarification = None

    def tearDown(self):
        self.db_patch.stop()
        self.tempdir.cleanup()

    def test_invalid_state_during_save_clears_retry_and_shows_message(self):
        draft = ExpenseDraft(
            amount="10",
            amount_status="clear",
            amount_evidence="10",
            currency="EGP",
            category="other",
            description="Taxi",
            merchant=None,
            expense_date=None,
        )
        st.session_state.held_submission = {
            "stage": "save",
            "message": "taxi 10",
            "images": [],
            "technician_id": "tech-1",
            "submission_id": 123,
            "drafts": [draft.model_dump(mode="json")],
            "action": "new_expense",
            "retry_count": 0,
        }
        with patch("chat_flow.complete_submission", side_effect=InvalidSubmissionStateError("not ready")):
            result = chat_flow._complete_drafts(123, [draft], message="taxi 10", images=[])

        self.assertFalse(result)
        self.assertIsNone(st.session_state.held_submission)
        self.assertTrue(st.session_state.chat_messages)
        self.assertIn("no longer be saved", st.session_state.chat_messages[-1]["content"].lower())


if __name__ == "__main__":
    unittest.main()
