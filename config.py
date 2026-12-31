import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "").strip()
MODEL = (
    os.getenv("MODEL", "gemini-flash-latest").strip() or "gemini-flash-latest"
)

LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
LANGFUSE_BASE_URL = os.getenv(
    "LANGFUSE_BASE_URL", "https://cloud.langfuse.com"
).strip()

_database_value = (
    os.getenv("DATABASE_PATH", "expenses.db").strip() or "expenses.db"
)
DATABASE_PATH = Path(_database_value)
if not DATABASE_PATH.is_absolute():
    DATABASE_PATH = BASE_DIR / DATABASE_PATH

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_IMAGE_BYTES = 30 * 1024 * 1024
MAX_IMAGES_PER_MESSAGE = 5
SUPPORTED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
