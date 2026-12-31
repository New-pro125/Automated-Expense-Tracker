import unittest
from decimal import Decimal

from errors import EvidenceMismatchError
from models import validate_clarification_evidence


class ClarificationEvidenceTests(unittest.TestCase):
    def test_reply_with_two_distinct_numbers_is_rejected(self):
        with self.assertRaises(EvidenceMismatchError):
            validate_clarification_evidence(
                Decimal("120"),
                "120",
                "it was 120 or 150",
                currency=None,
            )

    def test_reply_with_one_matching_number_is_accepted(self):
        validate_clarification_evidence(
            Decimal("120"),
            "120",
            "I paid 120 EGP",
            currency="EGP",
        )


if __name__ == "__main__":
    unittest.main()
