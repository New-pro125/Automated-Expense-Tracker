import streamlit as st
from chat_flow import process_turn, retry_unsaved_drafts
from config import DATABASE_PATH, GOOGLE_API_KEY, MAX_IMAGES_PER_MESSAGE
from monitoring import initialize_monitoring
from storage import initialize_database, list_expenses
from views import pending_question, render_chat_history, render_saved_expenses


def _render_sidebar(monitoring_enabled: bool, monitoring_message: str) -> None:
    with st.sidebar:
        st.header("App status")
        if GOOGLE_API_KEY:
            st.success("Gemini API key is configured")
        else:
            st.warning(
                "GOOGLE_API_KEY is missing. Add it to the project's .env file."
            )

        if monitoring_enabled:
            st.success(monitoring_message)
        else:
            st.info(monitoring_message)

        st.caption(f"Local database: {DATABASE_PATH.name}")
        st.caption(
            "Receipt images are sent to Gemini for extraction and are not stored "
            "in the local database."
        )


def _render_chat_tab() -> None:
    render_chat_history()
    try:
        pending = list_expenses(status="pending")
    except Exception:
        pending = []

    if not st.session_state.chat_messages and pending:
        with st.chat_message("assistant"):
            st.markdown(pending_question(pending[0]))

    unsaved = st.session_state.get("unsaved_drafts")
    if unsaved:
        st.warning("Extracted expenses are waiting to be saved.")
        if st.button("Retry saving expenses", type="primary"):
            retry_unsaved_drafts()
            st.rerun()

    uploaded_files = st.file_uploader(
        "Attach receipt images (JPG, PNG, or WEBP)",
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=True,
        key=f"receipt_upload_{st.session_state.upload_version}",
        disabled=bool(unsaved),
    )
    st.caption(
        f"Image limits: {MAX_IMAGES_PER_MESSAGE} per message · "
        "10 MB per image · 30 MB total. There is no message character limit."
    )
    user_message = st.chat_input(
        "Describe an expense or answer the current amount question…",
        disabled=bool(unsaved),
    )
    process_images = st.button(
        "Process selected receipt images",
        disabled=not uploaded_files or bool(unsaved),
    )

    if user_message is not None:
        clear_upload = process_turn(user_message, uploaded_files or [])
    elif process_images:
        clear_upload = process_turn("", uploaded_files or [])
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
        "Unclear amounts stay pending until you confirm them."
    )

    st.session_state.setdefault("chat_messages", [])
    st.session_state.setdefault("upload_version", 0)
    st.session_state.setdefault("unsaved_drafts", None)

    try:
        initialize_database()
    except Exception:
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
