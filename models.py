"""Typed data returned by the expense extraction agent."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ExpenseCategory = Literal["fuel", "parking", "spare_parts", "meals", "other"]
AmountStatus = Literal["clear", "unclear", "missing"]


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
            raise ValueError(
                "Currency must be a three-letter code such as EGP."
            )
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
                raise ValueError(
                    "An unclear or missing amount must not include an amount."
                )
            return self

        if self.amount is None:
            raise ValueError("A clear amount must be positive.")
        if not self.amount_evidence or not self.amount_evidence.strip():
            raise ValueError("A clear amount must include amount evidence.")

        return self


class ExpenseExtraction(BaseModel):
    expenses: list[ExpenseDraft] = Field(default_factory=list)
    message: str = Field(
        default="",
        max_length=500,
        description="Short response in the user's language when no expense was found",
    )


class AmountClarification(BaseModel):
    amount: Decimal | None = Field(default=None, gt=0)
    currency: str | None = Field(
        default=None,
        min_length=3,
        max_length=3,
        pattern=r"^[A-Za-z]{3}$",
    )
    evidence: str | None = None

    @model_validator(mode="after")
    def check_evidence(self) -> "AmountClarification":
        if self.amount is not None and (
            not self.evidence or not self.evidence.strip()
        ):
            raise ValueError(
                "A confirmed amount must include evidence from the reply."
            )
        return self
