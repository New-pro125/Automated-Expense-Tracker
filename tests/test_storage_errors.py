import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from errors import InvalidSubmissionStateError, MissingTechnicianIDError
from models import ExpenseDraft
import storage


class StorageErrorTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "expenses.db"
        self.db_patch = patch("config.DATABASE_PATH", self.db_path)
        self.db_patch.start()
        storage.initialize_database()

    def tearDown(self):
        self.db_patch.stop()
        self.tempdir.cleanup()

    def test_blank_technician_id_raises_app_error(self):
        with self.assertRaises(MissingTechnicianIDError):
            storage.start_submission("   ", "taxi", "text", [])

    def test_complete_submission_missing_raises_invalid_state(self):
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
        with self.assertRaises(InvalidSubmissionStateError):
            storage.complete_submission(999999, [draft])

    def test_complete_submission_not_ready_raises_invalid_state(self):
        submission_id = storage.start_submission("tech-1", "taxi 10", "text", [])
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "UPDATE submissions SET status = 'failed' WHERE id = ?",
                (submission_id,),
            )
            conn.commit()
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
        with self.assertRaises(InvalidSubmissionStateError):
            storage.complete_submission(submission_id, [draft])


if __name__ == "__main__":
    unittest.main()
