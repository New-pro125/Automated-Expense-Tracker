import os

from config import LANGFUSE_BASE_URL, LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY
from langfuse import get_client
from pydantic_ai import Agent
from pydantic_ai.models.instrumented import InstrumentationSettings

_client = None


def initialize_monitoring() -> tuple[bool, str]:
    global _client
    if not LANGFUSE_PUBLIC_KEY or not LANGFUSE_SECRET_KEY:
        return (
            False,
            "Langfuse is not configured; expense processing is available.",
        )

    try:
        os.environ.setdefault("LANGFUSE_BASE_URL", LANGFUSE_BASE_URL)
        _client = get_client()
        Agent.instrument_all(InstrumentationSettings(include_content=False))
        return (
            True,
            "Langfuse tracing is enabled; request content is excluded.",
        )
    except Exception:
        _client = None
        return (
            False,
            "Langfuse is unavailable; expense processing is still available.",
        )


def flush_traces() -> bool:
    if _client is None:
        return False
    try:
        _client.flush()
        return True
    except Exception:
        return False
