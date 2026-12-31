import streamlit as st

from chat_flow import (
    discard_held_submission,
    process_turn,
    retry_held_clarification,
    retry_held_submission,
)
from config import DATABASE_PATH, GOOGLE_API_KEY, MAX_IMAGES_PER_MESSAGE
from errors import DatabaseError
from monitoring import initialize_monitoring
from storage import initialize_database, list_expenses
from views import pending_question, render_chat_history, render_saved_expenses


def _render_sidebar(monitoring_enabled: bool, monitoring_message: str) -> None:
    with st.sidebar:
        st.header("Technician")
        st.text_input(
            "Technician ID",
            key="technician_id",
            max_chars=64,
            help="Recorded with each expense submission. This field does not authenticate identity.",
        )
        st.header("App status")
        if GOOGLE_API_KEY:
            st.success("Gemini API key is configured")
        else:
            st.warning("GOOGLE_API_KEY is missing. Add it to the local .env file.")

        if monitoring_enabled:
            st.success(monitoring_message)
        else:
            st.info(monitoring_message)

        st.caption(f"Local database: {DATABASE_PATH.name}")
        st.caption(
            "Receipt images are sent to Gemini and stored locally with the submission "
            "so Finance can review them."
        )


def _render_held_work() -> bool:
    held_submission = st.session_state.get("held_submission")
    if held_submission:
        st.warning("A submission is waiting to retry.")
        if held_submission.get("submission_id") is None:
            st.caption("The database could not save the submission yet.")
        else:
            st.caption(
                f"Submission #{held_submission['submission_id']} · {held_submission['stage']}"
            )
        retry_label = (
            "Retry saving" if held_submission.get("stage") == "save" else "Retry submission"
        )
        retry_column, discard_column = st.columns(2)
        with retry_column:
            if st.button(retry_label, type="primary"):
                completed = retry_held_submission(
                    st.session_state.get("technician_id", "")
                )
                if completed:
                    st.session_state.upload_version += 1
                st.rerun()
        with discard_column:
            if st.button("Discard submission"):
                if discard_held_submission():
                    st.session_state.upload_version += 1
                st.rerun()
        return True

    held_clarification = st.session_state.get("held_clarification")
    if held_clarification:
        st.warning("Your amount reply is waiting to retry.")
        retry_column, clear_column = st.columns(2)
        with retry_column:
            if st.button("Retry amount reply", type="primary"):
                retry_held_clarification()
                st.rerun()
        with clear_column:
            if st.button("Clear failed reply"):
                st.session_state.held_clarification = None
                st.rerun()
        return True
    return False


def _render_chat_tab() -> None:
    render_chat_history()
    if _render_held_work():
        return

    try:
        pending = list_expenses(status="pending")
        pending_available = True
    except DatabaseError:
        pending = []
        pending_available = False
        st.error(
            "The pending expense list is unavailable because the local database could not be read. "
            "Chat actions are disabled until the database is available again."
        )

    if not pending_available:
        return

    if not st.session_state.chat_messages and pending:
        with st.chat_message("assistant"):
            st.markdown(pending_question(pending[0]))

    action = "new_expense"
    if pending:
        action = st.radio(
            "Chat action",
            ["answer", "new_expense"],
            format_func=lambda value: (
                "Answer amount question" if value == "answer" else "Report a new expense"
            ),
            horizontal=True,
            key="pending_chat_action",
        )
        skip_column, cancel_column = st.columns(2)
        with skip_column:
            if st.button("Skip this expense"):
                process_turn("", [], st.session_state.technician_id, action="skip")
                st.rerun()
        with cancel_column:
            if st.button("Cancel pending questions"):
                process_turn("", [], st.session_state.technician_id, action="cancel")
                st.rerun()

    answer_mode = bool(pending) and action == "answer"
    uploaded_files = st.file_uploader(
        "Attach receipt images (JPG, PNG, or WEBP)",
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=True,
        key=f"receipt_upload_{st.session_state.upload_version}",
        disabled=answer_mode,
    )
    st.caption(
        f"Image limits: {MAX_IMAGES_PER_MESSAGE} per message · "
        "10 MB per image · 30 MB total. Images are retained in the local database."
    )
    user_message = st.chat_input(
        "Reply with one amount…" if answer_mode else "Describe an expense…",
    )
    process_images = st.button(
        "Process selected receipt images",
        disabled=not uploaded_files or answer_mode,
    )

    if user_message is not None:
        clear_upload = process_turn(
            user_message,
            uploaded_files or [],
            st.session_state.technician_id,
            action=action,
        )
    elif process_images:
        clear_upload = process_turn(
            "",
            uploaded_files or [],
            st.session_state.technician_id,
            action="new_expense",
        )
    else:
        return

    if clear_upload:
        st.session_state.upload_version += 1
    st.rerun()


def main() -> None:
    st.set_page_config(page_title="Tareeq Expense Chat", layout="wide")
    st.title("Tareeq expense assistant")
    st.caption(
        "Send a technician expense message or attach receipt images. "
        "Unclear amounts stay pending until you confirm, skip, or report another expense."
    )

    st.session_state.setdefault("chat_messages", [])
    st.session_state.setdefault("upload_version", 0)
    st.session_state.setdefault("held_submission", None)
    st.session_state.setdefault("held_clarification", None)
    st.session_state.setdefault("technician_id", "")

    try:
        initialize_database()
    except (DatabaseError, RuntimeError):
        st.error(
            "The local expense database could not be opened. "
            "Check the folder permissions and reload the app."
        )
        st.stop()

    monitoring_enabled, monitoring_message = initialize_monitoring()
    _render_sidebar(monitoring_enabled, monitoring_message)

    chat_tab, saved_tab = st.tabs(["Chat", "Saved expenses"])
    with chat_tab:
        _render_chat_tab()
    with saved_tab:
        render_saved_expenses()


if __name__ == "__main__":
    main()

