import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal

from config import DATABASE_PATH
from models import ExpenseDraft


@contextmanager
def _connection() -> Iterator[sqlite3.Connection]:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    """Create the local expense table if it does not exist yet."""
    with _connection() as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                expense_date TEXT,
                amount TEXT,
                amount_status TEXT NOT NULL,
                amount_evidence TEXT,
                currency TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                merchant TEXT,
                source_type TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('saved', 'pending'))
            )""")


def save_expenses(expenses: list[ExpenseDraft], source_type: str) -> list[int]:
    """Save clear expenses and retain incomplete ones as pending drafts."""
    ids: list[int] = []
    created_at = datetime.now(timezone.utc).isoformat()
    with _connection() as connection:
        for expense in expenses:
            saved = expense.amount_status == "clear"
            if saved and (expense.amount is None or expense.amount <= 0):
                raise ValueError(
                    "A clear expense must have a positive amount."
                )
            cursor = connection.execute(
                """INSERT INTO expenses (
                    created_at, expense_date, amount, amount_status,
                    amount_evidence, currency, category, description,
                    merchant, source_type, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    created_at,
                    (
                        expense.expense_date.isoformat()
                        if expense.expense_date
                        else None
                    ),
                    (
                        str(expense.amount)
                        if saved and expense.amount is not None
                        else None
                    ),
                    expense.amount_status,
                    expense.amount_evidence,
                    expense.currency,
                    expense.category,
                    expense.description,
                    expense.merchant,
                    source_type,
                    "saved" if saved else "pending",
                ),
            )
            ids.append(int(cursor.lastrowid))
    return ids


def _to_dict(row: sqlite3.Row) -> dict:
    item = dict(row)
    if item["amount"] is not None:
        item["amount"] = Decimal(item["amount"])
    return item


def list_expenses(status: str | None = None, limit: int = 500) -> list[dict]:
    """Return recent expenses, optionally filtered by saved or pending status."""
    order = "ASC" if status == "pending" else "DESC"
    with _connection() as connection:
        if status is None:
            rows = connection.execute(
                "SELECT * FROM expenses ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        else:
            rows = connection.execute(
                f"SELECT * FROM expenses WHERE status = ? ORDER BY id {order} LIMIT ?",
                (status, limit),
            ).fetchall()
    return [_to_dict(row) for row in rows]


def resolve_pending_expense(
    expense_id: int,
    amount: Decimal,
    evidence: str,
    currency: str | None = None,
) -> bool:
    """Complete a pending record with the amount explicitly supplied by a user."""
    if amount <= 0:
        raise ValueError("The amount must be greater than zero.")
    with _connection() as connection:
        if currency:
            cursor = connection.execute(
                """UPDATE expenses SET amount = ?, amount_status = 'clear',
                    amount_evidence = ?, currency = ?, status = 'saved'
                    WHERE id = ? AND status = 'pending'""",
                (str(amount), evidence, currency.upper(), expense_id),
            )
        else:
            cursor = connection.execute(
                """UPDATE expenses SET amount = ?, amount_status = 'clear',
                    amount_evidence = ?, status = 'saved'
                    WHERE id = ? AND status = 'pending'""",
                (str(amount), evidence, expense_id),
            )
    return cursor.rowcount == 1
