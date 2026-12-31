"""Typed data returned by the expense extraction agent."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from errors import EvidenceMismatchError

ExpenseCategory = Literal["fuel", "parking", "spare_parts", "meals", "other"]
AmountStatus = Literal["clear", "unclear", "missing"]

_DIGIT_TRANSLATION = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫",
    "01234567890123456789.",
)
_NUMBER_PATTERN = re.compile(r"(?<!\w)[+-]?\d+(?:[.,]\d+)*(?!\w)")


def normalize_for_match(text: str) -> str:
    translated = text.translate(_DIGIT_TRANSLATION)
    return re.sub(r"\s+", " ", translated).strip().casefold()


def numeric_tokens(text: str) -> list[Decimal]:
    normalized = text.translate(_DIGIT_TRANSLATION)
    tokens: list[Decimal] = []
    for match in _NUMBER_PATTERN.finditer(normalized):
        token = match.group()
        if token.startswith("-"):
            raise EvidenceMismatchError("Amounts must be positive.")
        token = token.lstrip("+")
        if "," in token and "." in token:
            if token.rfind(".") < token.rfind(","):
                raise EvidenceMismatchError("The amount separator is ambiguous.")
            token = token.replace(",", "")
        elif "," in token:
            groups = token.split(",")
            if not (1 < len(groups) and 1 <= len(groups[0]) <= 3 and all(
                len(group) == 3 for group in groups[1:]
            )):
                raise EvidenceMismatchError("The amount separator is ambiguous.")
            token = "".join(groups)
        elif token.count(".") > 1:
            raise EvidenceMismatchError("The amount separator is ambiguous.")
        try:
            tokens.append(Decimal(token))
        except InvalidOperation as exc:
            raise EvidenceMismatchError("The amount format is unclear.") from exc
    return tokens


def validate_clarification_evidence(
    amount: Decimal,
    evidence: str | None,
    raw_reply: str,
    currency: str | None = None,
) -> None:
    if not evidence or normalize_for_match(evidence) not in normalize_for_match(raw_reply):
        raise EvidenceMismatchError("The quoted evidence is not in the reply.")

    evidence_amounts = numeric_tokens(evidence)
    reply_amounts = numeric_tokens(raw_reply)
    if set(evidence_amounts) != {amount} or set(reply_amounts) != {amount}:
        raise EvidenceMismatchError("The reply does not support one distinct amount.")

    if currency:
        currency_pattern = re.compile(rf"(?<![A-Za-z]){re.escape(currency)}(?![A-Za-z])", re.I)
        if not currency_pattern.search(raw_reply):
            raise EvidenceMismatchError("The currency is not stated in the reply.")


def validate_extraction_evidence(
    drafts: list["ExpenseDraft"], raw_message: str, has_images: bool
) -> list["ExpenseDraft"]:
    if has_images:
        return drafts

    validated: list[ExpenseDraft] = []
    normalized_message = normalize_for_match(raw_message)
    for draft in drafts:
        if draft.amount_status != "clear" or draft.amount is None:
            validated.append(draft)
            continue
        evidence = draft.amount_evidence or ""
        try:
            valid = (
                normalize_for_match(evidence) in normalized_message
                and set(numeric_tokens(evidence)) == {draft.amount}
            )
        except EvidenceMismatchError:
            valid = False
        if valid:
            validated.append(draft)
        else:
            validated.append(
                draft.model_copy(update={"amount": None, "amount_status": "unclear"})
            )
    return validated


class ExpenseDraft(BaseModel):
    amount: Decimal | None = Field(
        default=None,
        gt=0,
        description="Explicit, unambiguous amount paid; null if unclear or missing",
    )
    amount_status: AmountStatus
    amount_evidence: str | None = Field(
        default=None,
        description="Short exact text visible in the message or receipt that supports the amount",
    )
    currency: str = Field(default="EGP", min_length=3, max_length=3)
    category: ExpenseCategory
    description: str = Field(min_length=2, max_length=200)
    merchant: str | None = Field(default=None, max_length=200)
    expense_date: date | None = None

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        code = value.strip().upper()
        if len(code) != 3 or not code.isalpha():
            raise ValueError("Currency must be a three-letter code such as EGP.")
        return code

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Description cannot be empty.")
        return cleaned

    @model_validator(mode="after")
    def check_amount_fields(self) -> "ExpenseDraft":
        if self.amount_status != "clear":
            if self.amount is not None:
                raise ValueError("An unclear or missing amount must not include an amount.")
            return self
        if self.amount is None:
            raise ValueError("A clear amount must be positive.")
        if not self.amount_evidence or not self.amount_evidence.strip():
            raise ValueError("A clear amount must include amount evidence.")
        return self


class ExpenseExtraction(BaseModel):
    expenses: list[ExpenseDraft] = Field(default_factory=list)
    message: str = Field(default="", max_length=500)


class AmountClarification(BaseModel):
    amount: Decimal | None = Field(default=None, gt=0)
    currency: str | None = Field(
        default=None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$"
    )
    evidence: str | None = None

    @model_validator(mode="after")
    def check_evidence(self) -> "AmountClarification":
        if self.amount is not None and not (self.evidence and self.evidence.strip()):
            raise ValueError("A confirmed amount must include evidence from the reply.")
        return self

