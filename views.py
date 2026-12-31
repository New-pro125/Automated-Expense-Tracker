import csv
import io
import re
from datetime import date
from decimal import Decimal

import streamlit as st
from errors import DatabaseError

from storage import (
    get_receipt_bytes,
    get_receipts_for_expense,
    list_expenses,
    list_submissions,
)

_CATEGORY_NAMES = {
    "fuel": "fuel",
    "parking": "parking",
    "spare_parts": "spare parts",
    "meals": "meals",
    "other": "expense",
}
_ARABIC_CATEGORY_NAMES = {
    "fuel": "الوقود",
    "parking": "موقف السيارات",
    "spare_parts": "قطع الغيار",
    "meals": "الوجبة",
    "other": "المصروف",
}
_CATEGORIES = ["fuel", "parking", "spare_parts", "meals", "other"]


def contains_arabic(text: str) -> bool:
    return re.search(r"[\u0600-\u06ff]", text) is not None


def pending_question(expense: dict, arabic: bool = False) -> str:
    description = expense.get("description") or _CATEGORY_NAMES.get(
        expense.get("category", "other"), "expense"
    )
    if arabic:
        label = _ARABIC_CATEGORY_NAMES.get(expense.get("category", "other"), "المصروف")
        return (
            f"لم أتمكن من تأكيد المبلغ لـ {description} ({label}). "
            "ما المبلغ المدفوع؟ اكتب مبلغًا واحدًا، أو اختر تخطي السؤال أو تسجيل مصروف جديد."
        )
    return (
        f"I couldn't confirm the amount for {description}. "
        "Reply with one amount, or choose Skip this expense or Report a new expense."
    )


def append_chat(
    role: str, content: str, attachments: list[str] | None = None
) -> None:
    st.session_state.chat_messages.append(
        {"role": role, "content": content, "attachments": attachments or []}
    )


def render_chat_history() -> None:
    for message in st.session_state.chat_messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message.get("attachments"):
                st.caption("Attached: " + ", ".join(message["attachments"]))


def _format_expense_row(item: dict) -> dict:
    amount = item.get("amount")
    return {
        "Saved at": item["created_at"].replace("T", " ")[:19],
        "Submitted at": (item.get("submitted_at") or "—").replace("T", " ")[:19],
        "Expense date": item.get("expense_date") or "—",
        "Technician": item.get("technician_id") or "UNKNOWN",
        "Amount": f"{amount} {item['currency']}" if amount is not None else "Needs amount",
        "Amount evidence": item.get("amount_evidence") or "—",
        "Category": item["category"].replace("_", " "),
        "Description": item["description"],
        "Merchant": item.get("merchant") or "—",
        "Status": item["status"],
        "Submission": item.get("submission_id") or "—",
        "Receipt files": item.get("receipt_names") or "—",
        "Original message": item.get("source_message") or "—",
        "Resolution": item.get("resolution_note") or "—",
    }


def _csv_safe(value: object) -> object:
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def _build_expense_csv(expenses: list[dict]) -> bytes:
    columns = [
        "expense_id", "created_at", "submitted_at", "expense_date", "technician_id",
        "amount", "currency", "category", "description", "merchant",
        "status", "amount_status", "amount_evidence", "resolution_note",
        "submission_id", "source_message", "receipt_names",
    ]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for item in expenses:
        writer.writerow({
            "expense_id": item["id"],
            "created_at": item["created_at"],
            "submitted_at": item.get("submitted_at") or "",
            "expense_date": item.get("expense_date") or "",
            "technician_id": item.get("technician_id") or "UNKNOWN",
            "amount": "" if item.get("amount") is None else str(item["amount"]),
            "currency": item["currency"],
            "category": item["category"],
            "description": _csv_safe(item["description"]),
            "merchant": _csv_safe(item.get("merchant") or ""),
            "status": item["status"],
            "amount_status": item["amount_status"],
            "amount_evidence": _csv_safe(item.get("amount_evidence") or ""),
            "resolution_note": _csv_safe(item.get("resolution_note") or ""),
            "submission_id": item.get("submission_id") or "",
            "source_message": _csv_safe(item.get("source_message") or ""),
            "receipt_names": _csv_safe(item.get("receipt_names") or ""),
        })
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def _date_bounds(selected: object) -> tuple[str | None, str | None]:
    if isinstance(selected, (tuple, list)):
        start = selected[0] if len(selected) > 0 else None
        end = selected[1] if len(selected) > 1 else None
    elif isinstance(selected, date):
        start = end = selected
    else:
        return None, None
    return (
        start.isoformat() if isinstance(start, date) else None,
        end.isoformat() if isinstance(end, date) else None,
    )


def _render_receipts(expenses: list[dict]) -> None:
    with st.expander("Receipt files"):
        found_receipt = False
        for item in expenses:
            try:
                receipts = get_receipts_for_expense(item["id"])
            except DatabaseError:
                st.error("Receipt files could not be read from the local database.")
                return
            if not receipts:
                continue
            found_receipt = True
            st.caption(f"Expense #{item['id']} · {item['description']}")
            for receipt in receipts:
                try:
                    content = get_receipt_bytes(receipt["id"])
                except DatabaseError:
                    st.error("Receipt files could not be read from the local database.")
                    return
                if content is None:
                    continue
                data, media_type, name = content
                st.download_button(
                    f"Download {name}",
                    data=data,
                    file_name=name,
                    mime=media_type,
                    key=f"receipt_{receipt['id']}",
                )
        if not found_receipt:
            st.caption("No receipt files are available for these expenses.")


def render_saved_expenses() -> None:
    st.subheader("Finance filters")
    date_selection = st.date_input("Date range", value=(), key="finance_dates")
    date_from, date_to = _date_bounds(date_selection)
    categories = st.multiselect("Category", _CATEGORIES, key="finance_categories")
    technician_id = st.text_input("Technician ID", key="finance_technician").strip()
    filters = {
        "date_from": date_from,
        "date_to": date_to,
        "categories": categories or None,
        "technician_id": technician_id or None,
    }

    try:
        saved = list_expenses(status="saved", limit=None, **filters)
        pending = list_expenses(status="pending", limit=None, **filters)
        skipped = list_expenses(status="skipped", limit=None, **filters)
        failed_submissions = list_submissions(status="failed", limit=100)
        discarded_submissions = list_submissions(status="discarded", limit=100)
    except DatabaseError:
        st.error("The local expense database could not be read. Please reload the app and try again.")
        return

    st.subheader("Saved expenses")
    totals: dict[str, Decimal] = {}
    for item in saved:
        amount = item.get("amount")
        if amount is not None:
            currency = item["currency"]
            totals[currency] = totals.get(currency, Decimal("0")) + amount
    if totals:
        metric_columns = st.columns(len(totals))
        for column, currency in zip(metric_columns, sorted(totals)):
            with column:
                st.metric(f"Total {currency}", f"{totals[currency]} {currency}")
    else:
        st.caption("No saved amounts match these filters.")

    if saved:
        st.dataframe([_format_expense_row(item) for item in saved], hide_index=True, width="stretch")
        st.download_button(
            "Download filtered CSV",
            data=_build_expense_csv(saved),
            file_name=f"expenses_{date.today().isoformat()}.csv",
            mime="text/csv",
            key="filtered_expense_csv",
        )
        _render_receipts(saved + pending + skipped)
    else:
        st.info("No expenses have been saved yet.")

    st.subheader("Waiting for an amount")
    if pending:
        st.dataframe([_format_expense_row(item) for item in pending], hide_index=True, width="stretch")
    else:
        st.caption("There are no pending expenses.")

    st.subheader("Skipped expenses")
    if skipped:
        st.dataframe([_format_expense_row(item) for item in skipped], hide_index=True, width="stretch")
    else:
        st.caption("There are no skipped expenses.")

    with st.expander("Failed or discarded submissions"):
        submissions = failed_submissions + discarded_submissions
        if submissions:
            st.dataframe(
                [
                    {
                        "Submitted at": row["created_at"],
                        "Technician": row["technician_id"],
                        "Source": row["source_type"],
                        "Status": row["status"],
                        "Error": row["error_type"] or "—",
                        "Message": row["message_text"],
                    }
                    for row in submissions
                ],
                hide_index=True,
                width="stretch",
            )
        else:
            st.caption("There are no failed submissions.")

