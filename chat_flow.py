from typing import Any

import streamlit as st
from agent import extract_amount_reply, extract_expenses
from config import GOOGLE_API_KEY
from models import ExpenseDraft
from monitoring import flush_traces
from storage import list_expenses, resolve_pending_expense, save_expenses
from uploads import prepare_uploads
from views import append_chat, contains_arabic, pending_question


def _process_pending_answer(message: str, pending: list[dict]) -> None:
    active = pending[0]
    if not GOOGLE_API_KEY:
        append_chat(
            "assistant",
            "GOOGLE_API_KEY is missing. Add it to the project's .env file to confirm this amount.",
        )
        return

    try:
        clarification = extract_amount_reply(message, active)
    except Exception:
        append_chat(
            "assistant",
            "I couldn't read that amount. Your pending expense is still there; please try again.",
        )
        return
    finally:
        flush_traces()

    if clarification.amount is None:
        if contains_arabic(message):
            response = (
                "من فضلك اكتب مبلغًا واحدًا واضحًا أكبر من صفر. "
                + pending_question(active, arabic=True)
            )
        else:
            response = (
                "I still need one clear positive amount. "
                + pending_question(active)
            )
        append_chat("assistant", response)
        return

    currency = clarification.currency or active["currency"]
    try:
        updated = resolve_pending_expense(
            expense_id=active["id"],
            amount=clarification.amount,
            evidence=clarification.evidence or message.strip(),
            currency=currency,
        )
    except Exception:
        append_chat(
            "assistant",
            "I couldn't save that amount because the local database had a problem. "
            "Your pending expense is still there; please try the amount again.",
        )
        return

    if not updated:
        append_chat(
            "assistant",
            "That pending expense changed before I could update it. "
            "Please check the saved-expenses page.",
        )
        return

    try:
        remaining = list_expenses(status="pending")
    except Exception:
        append_chat(
            "assistant",
            f"Recorded {clarification.amount} {active['currency']} for {active['description']}. "
            "I couldn't refresh the pending list, so please reload the Saved "
            "expenses tab.",
        )
        return

    if remaining:
        next_question = pending_question(
            remaining[0], arabic=contains_arabic(message)
        )
        append_chat(
            "assistant",
            f"Recorded {clarification.amount} for {active['description']}. {next_question}",
        )
    else:
        append_chat(
            "assistant",
            f"Recorded {clarification.amount} {currency} for {active['description']}.",
        )


def process_turn(message: str, uploaded_files: list[Any]) -> bool:
    cleaned_message = message.strip()
    images, upload_error = prepare_uploads(uploaded_files)
    names = [uploaded_file.name for uploaded_file in uploaded_files]
    shown_message = (
        cleaned_message
        or "Please extract the expenses from these receipt images."
    )
    append_chat("user", shown_message, names)
    with st.chat_message("user"):
        st.markdown(shown_message)
        if names:
            st.caption("Attached: " + ", ".join(names))

    try:
        pending = list_expenses(status="pending")
    except Exception:
        append_chat(
            "assistant",
            "I couldn't check the local expense database, so I did not send "
            "this message for extraction. Please try again.",
        )
        return False

    if pending:
        if images or upload_error:
            append_chat(
                "assistant",
                "Please answer the current amount question first. The attached "
                "image is still selected; I have not processed it yet.",
            )
            return False
        _process_pending_answer(cleaned_message, pending)
        return True

    if upload_error:
        append_chat("assistant", upload_error)
        return False
    if not cleaned_message and not images:
        append_chat(
            "assistant",
            "Write an expense message or attach a receipt image to begin.",
        )
        return False

    source_type = (
        "text and receipt"
        if cleaned_message and images
        else "receipt" if images else "text"
    )
    prompt = (
        cleaned_message
        or "Please extract each expense shown in the attached receipt image(s)."
    )
    if not GOOGLE_API_KEY:
        append_chat(
            "assistant",
            "GOOGLE_API_KEY is missing. Add it to the project's .env file.",
        )
        return True

    try:
        processing_message = (
            "Gemini is processing your message and receipt images…"
            if images and cleaned_message
            else (
                "Gemini is reading the receipt images…"
                if images
                else "Gemini is processing your message…"
            )
        )
        with st.chat_message("assistant"), st.spinner(processing_message):
            extraction = extract_expenses(
                prompt,
                [
                    {
                        "data": image["data"],
                        "media_type": image["media_type"],
                    }
                    for image in images
                ],
            )
    except Exception:
        append_chat(
            "assistant",
            "I couldn't process that message or receipt. Nothing was saved. "
            "Please try again, or attach a clearer image.",
        )
        return True
    finally:
        flush_traces()

    if not extraction.expenses:
        reply = (
            extraction.message.strip()
            or "I couldn't identify an expense. Please add more detail or attach a clearer receipt."
        )
        append_chat("assistant", reply)
        return True

    try:
        save_expenses(extraction.expenses, source_type)
    except Exception:
        st.session_state.unsaved_drafts = {
            "expenses": [
                item.model_dump(mode="json") for item in extraction.expenses
            ],
            "source_type": source_type,
        }
        append_chat(
            "assistant",
            "I extracted the expenses, but the database did not save them. "
            "They are held in this session; use **Retry saving expenses** below.",
        )
        return True

    saved_count = sum(
        item.amount_status == "clear" for item in extraction.expenses
    )
    try:
        pending = list_expenses(status="pending")
    except Exception:
        append_chat(
            "assistant",
            f"Saved {saved_count} expense{'s' if saved_count != 1 else ''}, "
            "but I couldn't refresh the pending list. Open Saved expenses and reload the app.",
        )
        return True

    if pending:
        summary = (
            f"Saved {saved_count} clear expense{'s' if saved_count != 1 else ''}. "
            if saved_count
            else ""
        )
        append_chat(
            "assistant",
            summary
            + pending_question(
                pending[0], arabic=contains_arabic(cleaned_message)
            ),
        )
    else:
        append_chat(
            "assistant",
            f"Saved {saved_count} expense{'s' if saved_count != 1 else ''} to the expense list.",
        )
    return True


def retry_unsaved_drafts() -> None:
    draft_bundle = st.session_state.get("unsaved_drafts")
    if not draft_bundle:
        return
    try:
        drafts = [
            ExpenseDraft.model_validate(item)
            for item in draft_bundle["expenses"]
        ]
        save_expenses(drafts, draft_bundle["source_type"])
    except Exception:
        st.error(
            "The database is still unavailable. Your extracted expenses remain in this session."
        )
        return
    st.session_state.unsaved_drafts = None
    append_chat("assistant", "The extracted expenses are now saved.")
    st.success("Expenses saved.")
