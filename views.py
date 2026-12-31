import re

import streamlit as st
from storage import list_expenses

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


def contains_arabic(text: str) -> bool:
    return re.search(r"[\u0600-\u06ff]", text) is not None


def pending_question(expense: dict, arabic: bool = False) -> str:
    description = expense.get("description") or _CATEGORY_NAMES.get(
        expense.get("category", "other"), "expense"
    )
    if arabic:
        category = expense.get("category", "other")
        label = _ARABIC_CATEGORY_NAMES.get(category, "المصروف")
        return (
            f"لم أتمكن من تأكيد المبلغ لـ {description} ({label}). "
            "ما المبلغ المدفوع؟ اكتب مبلغًا واحدًا."
        )
    return (
        f"I couldn't confirm the amount for {description}. "
        "What amount was paid? Please reply with one amount."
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
    amount = item["amount"]
    return {
        "Saved at": item["created_at"].replace("T", " ")[:19],
        "Expense date": item["expense_date"] or "—",
        "Amount": (
            f"{amount} {item['currency']}"
            if amount is not None
            else "Needs amount"
        ),
        "Category": item["category"].replace("_", " "),
        "Description": item["description"],
        "Merchant": item["merchant"] or "—",
        "Status": item["status"],
    }


def render_saved_expenses() -> None:
    try:
        saved = list_expenses(status="saved")
        pending = list_expenses(status="pending")
    except Exception:
        st.error(
            "The local expense database could not be read. Please reload the app and try again."
        )
        return

    st.subheader("Saved expenses")
    if saved:
        st.dataframe(
            [_format_expense_row(item) for item in saved],
            hide_index=True,
            width='stretch',
        )
    else:
        st.info("No expenses have been saved yet.")

    st.subheader("Waiting for an amount")
    if pending:
        st.dataframe(
            [_format_expense_row(item) for item in pending],
            hide_index=True,
            width='stretch',
        )
        st.caption(
            "Reply to the amount question in the Chat tab to complete the oldest pending expense."
        )
    else:
        st.caption("There are no pending expenses.")
