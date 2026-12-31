from functools import lru_cache
from typing import Any

from config import GOOGLE_API_KEY, MODEL
from models import AmountClarification, ExpenseExtraction
from prompts import AMOUNT_REPLY_RULES, EXTRACTION_RULES
from pydantic_ai import Agent, BinaryContent


@lru_cache(maxsize=1)
def get_agent() -> Agent[ExpenseExtraction]:
    if not GOOGLE_API_KEY:
        raise ValueError(
            "GOOGLE_API_KEY is missing. Add it to the project's .env file."
        )
    return Agent(
        f"google:{MODEL}",
        output_type=ExpenseExtraction,
        instructions=EXTRACTION_RULES,
        retries=2,
        defer_model_check=True,
    )


@lru_cache(maxsize=1)
def get_amount_agent() -> Agent[AmountClarification]:
    if not GOOGLE_API_KEY:
        raise ValueError(
            "GOOGLE_API_KEY is missing. Add it to the project's .env file."
        )
    return Agent(
        f"google:{MODEL}",
        output_type=AmountClarification,
        instructions=AMOUNT_REPLY_RULES,
        retries=2,
        defer_model_check=True,
    )


def extract_expenses(
    message: str,
    images: list[dict[str, Any]] | None = None,
) -> ExpenseExtraction:
    """Extract expenses from text and image bytes using Gemini."""
    user_content: list[str | BinaryContent] = [message]
    for image in images or []:
        user_content.append(
            BinaryContent(data=image["data"], media_type=image["media_type"])
        )

    result = get_agent().run_sync(user_content)
    return result.output


def extract_amount_reply(
    message: str, pending_expense: dict[str, Any]
) -> AmountClarification:
    context = (
        f"Pending category: {pending_expense['category']}\n"
        f"Pending description: {pending_expense['description']}\n"
        f"Existing currency: {pending_expense['currency']}\n"
        f"Technician reply: {message}"
    )
    result = get_amount_agent().run_sync(context)
    return result.output
