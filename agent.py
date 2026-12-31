import logging
import time
from functools import lru_cache
from typing import Any, Callable, TypeVar

from config import GOOGLE_API_KEY, MODEL
from errors import (
    AppError,
    ConfigurationError,
    classify_model_error,
    is_transient_model_error,
)
from models import (
    AmountClarification,
    ExpenseExtraction,
    validate_clarification_evidence,
)
from prompts import AMOUNT_REPLY_RULES, EXTRACTION_RULES
from pydantic_ai import Agent, BinaryContent

logger = logging.getLogger(__name__)
T = TypeVar("T")
_MAX_MODEL_ATTEMPTS = 3
_BASE_RETRY_SECONDS = 1.0


def _run_with_backoff(operation: Callable[[], T]) -> T:
    for attempt in range(_MAX_MODEL_ATTEMPTS):
        try:
            return operation()
        except Exception as exc:
            classified = classify_model_error(exc)
            if (
                not is_transient_model_error(exc)
                or attempt + 1 == _MAX_MODEL_ATTEMPTS
            ):
                raise classified from exc
            logger.warning(
                "Temporary model failure (classified=%s cause=%s retry=%s/%s)",
                type(classified).__name__,
                type(exc).__name__,
                attempt + 2,
                _MAX_MODEL_ATTEMPTS,
            )
            time.sleep(_BASE_RETRY_SECONDS * (2**attempt))
    raise RuntimeError("Model retry loop ended unexpectedly")


@lru_cache(maxsize=1)
def get_agent() -> Agent[ExpenseExtraction]:
    if not GOOGLE_API_KEY:
        raise ConfigurationError("GOOGLE_API_KEY is missing.")
    return Agent(
        f"google:{MODEL}",
        output_type=ExpenseExtraction,
        instructions=EXTRACTION_RULES,
        retries=0,
        defer_model_check=True,
    )


@lru_cache(maxsize=1)
def get_amount_agent() -> Agent[AmountClarification]:
    if not GOOGLE_API_KEY:
        raise ConfigurationError("GOOGLE_API_KEY is missing.")
    return Agent(
        f"google:{MODEL}",
        output_type=AmountClarification,
        instructions=AMOUNT_REPLY_RULES,
        retries=0,
        defer_model_check=True,
    )


def extract_expenses(
    message: str,
    images: list[dict[str, Any]] | None = None,
) -> ExpenseExtraction:
    content: list[str | BinaryContent] = [message]
    for image in images or []:
        content.append(
            BinaryContent(data=image["data"], media_type=image["media_type"])
        )
    return _run_with_backoff(lambda: get_agent().run_sync(content).output)


def extract_amount_reply(
    message: str, pending_expense: dict[str, Any]
) -> AmountClarification:
    context = (
        f"Pending category: {pending_expense['category']}\n"
        f"Pending description: {pending_expense['description']}\n"
        f"Existing currency: {pending_expense['currency']}\n"
        f"Technician reply: {message}"
    )
    result = _run_with_backoff(
        lambda: get_amount_agent().run_sync(context).output
    )
    if result.amount is not None:
        validate_clarification_evidence(
            result.amount, result.evidence, message, result.currency
        )
    return result
