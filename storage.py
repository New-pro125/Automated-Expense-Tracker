import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import config
from errors import DatabaseError, InvalidSubmissionStateError, MissingTechnicianIDError
from models import ExpenseDraft

SCHEMA_VERSION = 1
UNKNOWN_TECHNICIAN = "UNKNOWN"


@contextmanager
def _connection(*, transaction: bool = False) -> Iterator[sqlite3.Connection]:
    connection: sqlite3.Connection | None = None
    try:
        database_path: Path = config.DATABASE_PATH
        database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        if transaction:
            connection.execute("BEGIN IMMEDIATE")
        yield connection
        if transaction:
            connection.commit()
    except (sqlite3.Error, OSError) as exc:
        if connection is not None and connection.in_transaction:
            connection.rollback()
        raise DatabaseError("SQLite operation failed.") from exc
    except Exception:
        if connection is not None and connection.in_transaction:
            connection.rollback()
        raise
    finally:
        if connection is not None:
            connection.close()


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone() is not None


def _create_expenses(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE expenses (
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
            status TEXT NOT NULL CHECK (status IN ('saved', 'pending', 'skipped')),
            submission_id INTEGER REFERENCES submissions(id),
            resolution_note TEXT,
            resolved_at TEXT
        )"""
    )


def initialize_database() -> None:
    """Create the schema or migrate existing expense rows without data loss."""
    with _connection(transaction=True) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"Database schema version {version} is newer than supported version {SCHEMA_VERSION}."
            )
        if version == SCHEMA_VERSION:
            return

        connection.execute(
            """CREATE TABLE IF NOT EXISTS submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                technician_id TEXT NOT NULL,
                message_text TEXT NOT NULL,
                source_type TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('processing', 'completed', 'no_expenses', 'failed', 'discarded')
                ),
                attempt_count INTEGER NOT NULL DEFAULT 0,
                error_type TEXT,
                error_message TEXT
            )"""
        )

        if _table_exists(connection, "expenses"):
            connection.execute("ALTER TABLE expenses RENAME TO expenses_legacy")
            _create_expenses(connection)
            connection.execute(
                """INSERT INTO expenses (
                    id, created_at, expense_date, amount, amount_status,
                    amount_evidence, currency, category, description, merchant,
                    source_type, status, submission_id, resolution_note, resolved_at
                )
                SELECT id, created_at, expense_date, amount, amount_status,
                       amount_evidence, currency, category, description, merchant,
                       source_type, status, NULL, NULL, NULL
                FROM expenses_legacy"""
            )
            connection.execute("DROP TABLE expenses_legacy")
        else:
            _create_expenses(connection)

        connection.execute(
            """CREATE TABLE receipts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                submission_id INTEGER NOT NULL REFERENCES submissions(id),
                original_name TEXT NOT NULL,
                media_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                content BLOB NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE expense_receipts (
                expense_id INTEGER NOT NULL REFERENCES expenses(id),
                receipt_id INTEGER NOT NULL REFERENCES receipts(id),
                PRIMARY KEY (expense_id, receipt_id)
            )"""
        )
        connection.execute("CREATE INDEX expenses_status_id ON expenses(status, id)")
        connection.execute("CREATE INDEX expenses_date ON expenses(expense_date)")
        connection.execute("CREATE INDEX expenses_submission_id ON expenses(submission_id)")
        connection.execute("CREATE INDEX submissions_technician_id ON submissions(technician_id)")
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def start_submission(
    technician_id: str,
    message_text: str,
    source_type: str,
    images: list[dict],
) -> int:
    technician = technician_id.strip()
    if not technician:
        raise MissingTechnicianIDError("Technician ID is required.")
    created_at = datetime.now(timezone.utc).isoformat()
    with _connection(transaction=True) as connection:
        cursor = connection.execute(
            """INSERT INTO submissions (
                created_at, technician_id, message_text, source_type, status
            ) VALUES (?, ?, ?, ?, 'processing')""",
            (created_at, technician, message_text, source_type),
        )
        submission_id = int(cursor.lastrowid)
        for image in images:
            data = image["data"]
            connection.execute(
                """INSERT INTO receipts (
                    submission_id, original_name, media_type, size_bytes, sha256, content
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    submission_id,
                    image["name"],
                    image["media_type"],
                    len(data),
                    hashlib.sha256(data).hexdigest(),
                    sqlite3.Binary(data),
                ),
            )
    return submission_id


def mark_submission_processing(submission_id: int) -> None:
    with _connection(transaction=True) as connection:
        connection.execute(
            """UPDATE submissions SET status = 'processing', error_type = NULL,
                error_message = NULL, attempt_count = attempt_count + 1
               WHERE id = ? AND status IN ('failed', 'processing')""",
            (submission_id,),
        )


def mark_submission_failed(
    submission_id: int, error_type: str, user_message: str
) -> None:
    with _connection(transaction=True) as connection:
        connection.execute(
            """UPDATE submissions SET status = 'failed', error_type = ?,
                error_message = ? WHERE id = ? AND status != 'discarded'""",
            (error_type[:80], user_message[:250], submission_id),
        )


def mark_submission_no_expenses(submission_id: int) -> None:
    with _connection(transaction=True) as connection:
        connection.execute(
            """UPDATE submissions SET status = 'no_expenses', error_type = NULL,
                error_message = NULL WHERE id = ? AND status = 'processing'""",
            (submission_id,),
        )


def discard_submission(submission_id: int) -> None:
    with _connection(transaction=True) as connection:
        connection.execute(
            """UPDATE submissions SET status = 'discarded'
               WHERE id = ? AND status IN ('processing', 'failed')""",
            (submission_id,),
        )


def complete_submission(
    submission_id: int,
    expenses: list[ExpenseDraft],
) -> list[int]:
    created_at = datetime.now(timezone.utc).isoformat()
    with _connection(transaction=True) as connection:
        submission = connection.execute(
            "SELECT source_type, status FROM submissions WHERE id = ?",
            (submission_id,),
        ).fetchone()
        if submission is None:
            raise InvalidSubmissionStateError("Submission does not exist.")
        if submission["status"] == "completed":
            return [
                row["id"]
                for row in connection.execute(
                    "SELECT id FROM expenses WHERE submission_id = ? ORDER BY id",
                    (submission_id,),
                )
            ]
        if submission["status"] != "processing":
            raise InvalidSubmissionStateError("Submission is not ready to be completed.")

        receipts = [
            row["id"]
            for row in connection.execute(
                "SELECT id FROM receipts WHERE submission_id = ? ORDER BY id",
                (submission_id,),
            )
        ]
        expense_ids: list[int] = []
        for expense in expenses:
            is_saved = expense.amount_status == "clear"
            if is_saved and (expense.amount is None or expense.amount <= 0):
                raise ValueError("A clear expense must have a positive amount.")
            cursor = connection.execute(
                """INSERT INTO expenses (
                    created_at, expense_date, amount, amount_status, amount_evidence,
                    currency, category, description, merchant, source_type, status,
                    submission_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    created_at,
                    expense.expense_date.isoformat() if expense.expense_date else None,
                    str(expense.amount) if is_saved and expense.amount is not None else None,
                    expense.amount_status,
                    expense.amount_evidence,
                    expense.currency,
                    expense.category,
                    expense.description,
                    expense.merchant,
                    submission["source_type"],
                    "saved" if is_saved else "pending",
                    submission_id,
                ),
            )
            expense_id = int(cursor.lastrowid)
            expense_ids.append(expense_id)
            for receipt_id in receipts:
                connection.execute(
                    """INSERT INTO expense_receipts (expense_id, receipt_id)
                       VALUES (?, ?)""",
                    (expense_id, receipt_id),
                )
        connection.execute(
            """UPDATE submissions SET status = 'completed', error_type = NULL,
                error_message = NULL WHERE id = ?""",
            (submission_id,),
        )
    return expense_ids


def _to_dict(row: sqlite3.Row) -> dict:
    item = dict(row)
    if item.get("amount") is not None:
        item["amount"] = Decimal(item["amount"])
    return item


def list_expenses(
    status: str | None = None,
    limit: int | None = 500,
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    categories: list[str] | None = None,
    technician_id: str | None = None,
) -> list[dict]:
    clauses: list[str] = []
    params: list[object] = []
    if status:
        if status not in {"saved", "pending", "skipped"}:
            raise ValueError("Unsupported expense status.")
        clauses.append("e.status = ?")
        params.append(status)
    if date_from:
        clauses.append(
            "COALESCE(e.expense_date, substr(s.created_at, 1, 10), "
            "substr(e.created_at, 1, 10)) >= ?"
        )
        params.append(date_from)
    if date_to:
        clauses.append(
            "COALESCE(e.expense_date, substr(s.created_at, 1, 10), "
            "substr(e.created_at, 1, 10)) <= ?"
        )
        params.append(date_to)
    if categories:
        placeholders = ", ".join("?" for _ in categories)
        clauses.append(f"e.category IN ({placeholders})")
        params.extend(categories)
    if technician_id:
        clauses.append("s.technician_id = ?")
        params.append(technician_id.strip())

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order = "ASC" if status == "pending" else "DESC"
    sql = f"""SELECT e.*, s.technician_id, s.message_text AS source_message,
                     s.created_at AS submitted_at,
                     (SELECT group_concat(r.original_name, ', ')
                        FROM expense_receipts er
                        JOIN receipts r ON r.id = er.receipt_id
                       WHERE er.expense_id = e.id) AS receipt_names
                FROM expenses e
                LEFT JOIN submissions s ON s.id = e.submission_id
                {where}
               ORDER BY e.id {order}"""
    if limit is not None:
        if limit < 0:
            raise ValueError("Limit must be zero or greater.")
        sql += " LIMIT ?"
        params.append(limit)
    with _connection() as connection:
        rows = connection.execute(sql, params).fetchall()
    return [_to_dict(row) for row in rows]


def list_submissions(
    status: str | None = None, limit: int = 100
) -> list[dict]:
    params: list[object] = []
    where = ""
    if status:
        where = "WHERE status = ?"
        params.append(status)
    params.append(limit)
    with _connection() as connection:
        rows = connection.execute(
            f"SELECT * FROM submissions {where} ORDER BY id DESC LIMIT ?", params
        ).fetchall()
    return [dict(row) for row in rows]


def get_receipts_for_expense(expense_id: int) -> list[dict]:
    with _connection() as connection:
        rows = connection.execute(
            """SELECT r.id, r.original_name, r.media_type, r.size_bytes, r.sha256
                 FROM receipts r
                 JOIN expense_receipts er ON er.receipt_id = r.id
                WHERE er.expense_id = ? ORDER BY r.id""",
            (expense_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_receipt_bytes(receipt_id: int) -> tuple[bytes, str, str] | None:
    with _connection() as connection:
        row = connection.execute(
            "SELECT content, media_type, original_name FROM receipts WHERE id = ?",
            (receipt_id,),
        ).fetchone()
    if row is None:
        return None
    return bytes(row["content"]), row["media_type"], row["original_name"]


def resolve_pending_expense(
    expense_id: int,
    amount: Decimal,
    evidence: str,
    currency: str | None = None,
) -> bool:
    if amount <= 0:
        raise ValueError("The amount must be greater than zero.")
    with _connection(transaction=True) as connection:
        if currency:
            cursor = connection.execute(
                """UPDATE expenses SET amount = ?, amount_status = 'clear',
                    amount_evidence = ?, currency = ?, status = 'saved',
                    resolved_at = ?
                    WHERE id = ? AND status = 'pending'""",
                (
                    str(amount),
                    evidence,
                    currency.upper(),
                    datetime.now(timezone.utc).isoformat(),
                    expense_id,
                ),
            )
        else:
            cursor = connection.execute(
                """UPDATE expenses SET amount = ?, amount_status = 'clear',
                    amount_evidence = ?, status = 'saved', resolved_at = ?
                    WHERE id = ? AND status = 'pending'""",
                (str(amount), evidence, datetime.now(timezone.utc).isoformat(), expense_id),
            )
    return cursor.rowcount == 1


def skip_pending_expense(expense_id: int, reason: str) -> bool:
    with _connection(transaction=True) as connection:
        cursor = connection.execute(
            """UPDATE expenses SET status = 'skipped', resolution_note = ?,
                resolved_at = ? WHERE id = ? AND status = 'pending'""",
            (
                reason[:200],
                datetime.now(timezone.utc).isoformat(),
                expense_id,
            ),
        )
    return cursor.rowcount == 1


def skip_all_pending_expenses(reason: str) -> int:
    with _connection(transaction=True) as connection:
        cursor = connection.execute(
            """UPDATE expenses SET status = 'skipped', resolution_note = ?,
                resolved_at = ? WHERE status = 'pending'""",
            (reason[:200], datetime.now(timezone.utc).isoformat()),
        )
    return cursor.rowcount

