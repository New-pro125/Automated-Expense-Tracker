import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import streamlit as st

from models import ExpenseDraft, ExpenseExtraction
import chat_flow
import storage


class ExtractionFlowTests(unittest.TestCase):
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

    def test_clear_unclear_missing_extraction_results(self):
        extraction = ExpenseExtraction(
            expenses=[
                ExpenseDraft(
                    amount="120.50",
                    amount_status="clear",
                    amount_evidence="120.50 EGP",
                    currency="EGP",
                    category="fuel",
                    description="Fuel",
                    merchant="Station",
                    expense_date=None,
                ),
                ExpenseDraft(
                    amount=None,
                    amount_status="unclear",
                    amount_evidence=None,
                    currency="EGP",
                    category="parking",
                    description="Parking",
                    merchant=None,
                    expense_date=None,
                ),
                ExpenseDraft(
                    amount=None,
                    amount_status="missing",
                    amount_evidence=None,
                    currency="EGP",
                    category="meals",
                    description="Meal",
                    merchant=None,
                    expense_date=None,
                ),
            ],
            message="ok",
        )

        with patch("chat_flow.extract_expenses", return_value=extraction), patch(
            "chat_flow.flush_traces"
        ):
            ok = chat_flow.process_turn(
                "Fuel 120.50 EGP, parking unclear, meal missing receipt amount",
                [],
                "tech-1",
                action="new_expense",
            )

        self.assertTrue(ok)
        rows = storage.list_expenses()
        by_status = {(row["description"], row["status"]) for row in rows}
        self.assertIn(("Fuel", "saved"), by_status)
        self.assertIn(("Parking", "pending"), by_status)
        self.assertIn(("Meal", "pending"), by_status)
        saved = [row for row in rows if row["description"] == "Fuel"][0]
        self.assertEqual(str(saved["amount"]), "120.50")
        self.assertEqual(saved["technician_id"], "tech-1")


if __name__ == "__main__":
    unittest.main()
