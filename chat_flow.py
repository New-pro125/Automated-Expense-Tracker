import logging
from decimal import Decimal
from typing import Any, Literal

import streamlit as st
from agent import extract_amount_reply, extract_expenses
from config import GOOGLE_API_KEY
from errors import (
    AppError,
    ConfigurationError,
    DatabaseError,
    EvidenceMismatchError,
    InvalidSubmissionStateError,
    classify_model_error,
    user_message,
)
from models import ExpenseDraft, validate_extraction_evidence
from monitoring import flush_traces
from storage import (
    complete_submission,
    discard_submission,
    list_expenses,
    mark_submission_failed,
    mark_submission_no_expenses,
    mark_submission_processing,
    resolve_pending_expense,
    skip_all_pending_expenses,
    skip_pending_expense,
    start_submission,
)
from uploads import prepare_uploads
from views import append_chat, contains_arabic, pending_question

logger = logging.getLogger(__name__)
TurnAction = Literal["answer", "skip", "cancel", "new_expense"]


class _HeldUpload:
    def __init__(self, image: dict):
        self.name = image["name"]
        self.type = image["media_type"]
        self.size = len(image["data"])
        self._data = image["data"]

    def getvalue(self) -> bytes:
        return self._data


def _safe_error_details(error: Exception) -> str:
    cause = error.__cause__
    details: list[str] = [f"cause={type(cause).__name__}" if cause else "cause=none"]
    status = getattr(cause, "status_code", None) or getattr(error, "status_code", None)
    if status is not None:
        details.append(f"status={status}")
    code = getattr(cause, "code", None) or getattr(error, "code", None)
    if code is not None and not isinstance(code, (str, int)):
        code = type(code).__name__
    if isinstance(code, (str, int)):
        details.append(f"code={code}")
    sqlite_name = getattr(cause, "sqlite_errorname", None)
    if isinstance(sqlite_name, str):
        details.append(f"sqlite={sqlite_name}")
    return " ".join(details)


def _log_error(
    error: Exception,
    *,
    operation: str,
    submission_id: int | None = None,
    retry_attempt: int | None = None,
) -> AppError:
    app_error = classify_model_error(error)
    context = [
        f"operation={operation}",
        f"error={type(app_error).__name__}",
        _safe_error_details(app_error),
    ]
    if submission_id is not None:
        context.append(f"submission_id={submission_id}")
    if retry_attempt is not None:
        context.append(f"retry_attempt={retry_attempt}")
    logger.warning("Expense operation failed (%s)", " ".join(context))
    return app_error


def _source_type(message: str, images: list[dict]) -> str:
    if message and images:
        return "text and receipt"
    return "receipt" if images else "text"


def _hold_submission(
    *,
    stage: str,
    message: str,
    images: list[dict],
    technician_id: str,
    submission_id: int | None,
    drafts: list[dict] | None = None,
    action: TurnAction = "new_expense",
) -> None:
    current = st.session_state.get("held_submission") or {}
    st.session_state.held_submission = {
        "stage": stage,
        "message": message,
        "images": images,
        "technician_id": technician_id,
        "submission_id": submission_id,
        "drafts": drafts,
        "action": action,
        "retry_count": current.get("retry_count", 0),
    }


def _mark_failed(submission_id: int | None, error: AppError) -> None:
    if submission_id is None:
        return
    try:
        mark_submission_failed(
            submission_id, type(error).__name__, user_message(error)
        )
    except DatabaseError:
        logger.warning("Could not update failed submission status in SQLite")


def _complete_drafts(
    submission_id: int,
    drafts: list[ExpenseDraft],
    *,
    message: str,
    images: list[dict],
) -> bool:
    try:
        complete_submission(submission_id, drafts)
    except InvalidSubmissionStateError as exc:
        error = _log_error(exc, operation="save_submission", submission_id=submission_id)
        st.session_state.held_submission = None
        append_chat("assistant", user_message(error))
        return False
    except DatabaseError as exc:
        error = _log_error(exc, operation="save_submission", submission_id=submission_id)
        _mark_failed(submission_id, error)
        _hold_submission(
            stage="save",
            message=message,
            images=images,
            technician_id=st.session_state.get("technician_id", ""),
            submission_id=submission_id,
            drafts=[draft.model_dump(mode="json") for draft in drafts],
        )
        append_chat("assistant", user_message(error))
        return False

    st.session_state.held_submission = None
    saved_count = sum(draft.amount_status == "clear" for draft in drafts)
    try:
        pending = list_expenses(status="pending")
    except DatabaseError:
        append_chat(
            "assistant",
            f"Saved {saved_count} clear expense(s). Open Saved expenses to refresh the pending list.",
        )
        return True

    if pending:
        summary = (
            f"Saved {saved_count} clear expense(s). " if saved_count else ""
        )
        append_chat(
            "assistant",
            summary + pending_question(pending[0], arabic=contains_arabic(message)),
        )
    else:
        append_chat(
            "assistant",
            f"Saved {saved_count} expense(s) to the expense list.",
        )
    return True


def _continue_submission(held: dict, *, retry: bool) -> bool:
    message = held["message"]
    images = held["images"]
    technician_id = held["technician_id"]
    submission_id = held.get("submission_id")

    if submission_id is None:
        try:
            submission_id = start_submission(
                technician_id,
                message,
                _source_type(message, images),
                images,
            )
        except DatabaseError as exc:
            error = _log_error(exc, operation="start_submission")
            _hold_submission(
                stage="start",
                message=message,
                images=images,
                technician_id=technician_id,
                submission_id=None,
            )
            append_chat("assistant", user_message(error))
            return False
        held["submission_id"] = submission_id
        held["stage"] = "extract"
    elif retry:
        try:
            mark_submission_processing(submission_id)
        except DatabaseError as exc:
            error = _log_error(exc, operation="mark_processing", submission_id=submission_id)
            append_chat("assistant", user_message(error))
            return False

    if held["stage"] == "save":
        drafts = [ExpenseDraft.model_validate(item) for item in held["drafts"]]
        return _complete_drafts(
            submission_id, drafts, message=message, images=images
        )

    if not GOOGLE_API_KEY:
        error = ConfigurationError("GOOGLE_API_KEY is missing.")
        _mark_failed(submission_id, error)
        _hold_submission(
            stage="extract",
            message=message,
            images=images,
            technician_id=technician_id,
            submission_id=submission_id,
        )
        append_chat("assistant", user_message(error))
        return False

    prompt = message or "Please extract each expense shown in the attached receipt image(s)."
    try:
        with st.spinner("Gemini is processing the submission…"):
            extraction = extract_expenses(prompt, images)
    except Exception as exc:
        error = _log_error(
            exc,
            operation="extract",
            submission_id=submission_id,
            retry_attempt=held.get("retry_count"),
        )
        _mark_failed(submission_id, error)
        _hold_submission(
            stage="extract",
            message=message,
            images=images,
            technician_id=technician_id,
            submission_id=submission_id,
        )
        append_chat("assistant", user_message(error))
        return False
    finally:
        flush_traces()

    if not extraction.expenses:
        try:
            mark_submission_no_expenses(submission_id)
        except DatabaseError as exc:
            error = _log_error(exc, operation="mark_no_expenses", submission_id=submission_id)
            _mark_failed(submission_id, error)
            _hold_submission(
                stage="extract",
                message=message,
                images=images,
                technician_id=technician_id,
                submission_id=submission_id,
            )
            append_chat("assistant", user_message(error))
            return False
        st.session_state.held_submission = None
        append_chat(
            "assistant",
            extraction.message.strip()
            or "I couldn't identify an expense. Please add more detail or attach a clearer receipt.",
        )
        return True

    drafts = validate_extraction_evidence(
        extraction.expenses, message, bool(images)
    )
    return _complete_drafts(
        submission_id, drafts, message=message, images=images
    )


def _process_pending_answer(message: str, pending: list[dict]) -> bool:
    active = pending[0]
    if not GOOGLE_API_KEY:
        error = ConfigurationError("GOOGLE_API_KEY is missing.")
        st.session_state.held_clarification = {
            "expense_id": active["id"],
            "message": message,
            "stage": "model",
        }
        append_chat("assistant", user_message(error))
        return False

    try:
        clarification = extract_amount_reply(message, active)
    except Exception as exc:
        error = _log_error(exc, operation="clarify_amount")
        if isinstance(error, EvidenceMismatchError):
            st.session_state.held_clarification = None
            append_chat("assistant", user_message(error))
            return True
        st.session_state.held_clarification = {
            "expense_id": active["id"],
            "message": message,
            "stage": "model",
        }
        append_chat("assistant", user_message(error))
        return False
    finally:
        flush_traces()

    if clarification.amount is None:
        response = (
            "من فضلك اكتب مبلغًا واحدًا واضحًا أكبر من صفر. "
            + pending_question(active, arabic=True)
            if contains_arabic(message)
            else "I still need one clear positive amount. " + pending_question(active)
        )
        st.session_state.held_clarification = None
        append_chat("assistant", response)
        return True

    currency = clarification.currency or active["currency"]
    try:
        updated = resolve_pending_expense(
            active["id"],
            clarification.amount,
            clarification.evidence or message.strip(),
            currency,
        )
    except DatabaseError as exc:
        error = _log_error(exc, operation="save_clarification")
        st.session_state.held_clarification = {
            "expense_id": active["id"],
            "message": message,
            "stage": "save",
            "amount": str(clarification.amount),
            "evidence": clarification.evidence,
            "currency": currency,
        }
        append_chat("assistant", user_message(error))
        return False

    if not updated:
        st.session_state.held_clarification = None
        append_chat(
            "assistant",
            "That pending expense changed before I could update it. Please check Saved expenses.",
        )
        return True

    st.session_state.held_clarification = None
    try:
        remaining = list_expenses(status="pending")
    except DatabaseError:
        append_chat(
            "assistant",
            f"Recorded {clarification.amount} {currency} for {active['description']}. "
            "Open Saved expenses to refresh the pending list.",
        )
        return True
    if remaining:
        append_chat(
            "assistant",
            f"Recorded {clarification.amount} {currency} for {active['description']}. "
            + pending_question(remaining[0], arabic=contains_arabic(message)),
        )
    else:
        append_chat(
            "assistant",
            f"Recorded {clarification.amount} {currency} for {active['description']}.",
        )
    return True


def process_turn(
    message: str,
    uploaded_files: list[Any],
    technician_id: str,
    action: TurnAction = "answer",
    *,
    append_user_message: bool = True,
) -> bool:
    cleaned_message = message.strip()
    if action in {"skip", "cancel"}:
        images, upload_error = [], None
    else:
        images, upload_error = prepare_uploads(uploaded_files)

    if upload_error:
        if cleaned_message:
            append_chat("user", cleaned_message)
        append_chat("assistant", upload_error)
        return False

    try:
        pending = list_expenses(status="pending")
    except DatabaseError as exc:
        error = _log_error(exc, operation="list_pending")
        if cleaned_message or images:
            shown_message = cleaned_message or "Please extract the expenses from these receipt images."
            if append_user_message:
                append_chat("user", shown_message, [image["name"] for image in images])
            _hold_submission(
                stage="route",
                message=cleaned_message,
                images=images,
                technician_id=technician_id,
                submission_id=None,
                action=action,
            )
        append_chat("assistant", user_message(error))
        return False

    if action == "skip":
        if not pending:
            append_chat("assistant", "There are no pending expenses to skip.")
            return True
        try:
            skip_pending_expense(pending[0]["id"], "Skipped by technician")
        except DatabaseError as exc:
            append_chat(
                "assistant",
                user_message(_log_error(exc, operation="skip_pending")),
            )
            return False
        append_chat("assistant", "Skipped that expense and kept it in the audit history.")
        return False

    if action == "cancel":
        try:
            skipped = skip_all_pending_expenses("Cancelled by technician")
        except DatabaseError as exc:
            append_chat(
                "assistant",
                user_message(_log_error(exc, operation="cancel_pending")),
            )
            return False
        append_chat(
            "assistant",
            f"Cancelled {skipped} pending amount question(s). They remain in the audit history.",
        )
        return False

    if action == "answer" and pending and (images or upload_error):
        append_chat(
            "assistant",
            "Choose Report a new expense to submit receipt images. The current question accepts a text amount reply.",
        )
        return False

    if action == "answer" and pending:
        if not cleaned_message:
            append_chat("assistant", pending_question(pending[0]))
            return False
        if append_user_message:
            append_chat("user", cleaned_message)
        return _process_pending_answer(cleaned_message, pending)

    if action == "answer" and not pending and (cleaned_message or images):
        append_chat(
            "assistant",
            "There is no open amount question. Choose Report a new expense to submit this message.",
        )
        return False

    if not cleaned_message and not images:
        append_chat("assistant", "Write an expense message or attach a receipt image to begin.")
        return False

    technician = technician_id.strip()
    if not technician:
        append_chat("assistant", "Enter a Technician ID in the sidebar before submitting an expense.")
        return False

    shown_message = cleaned_message or "Please extract the expenses from these receipt images."
    names = [image["name"] for image in images]
    if append_user_message:
        append_chat("user", shown_message, names)
    held = {
        "stage": "start",
        "message": cleaned_message,
        "images": images,
        "technician_id": technician,
        "submission_id": None,
        "drafts": None,
    }
    return _continue_submission(held, retry=False)


def retry_held_submission(technician_id: str | None = None) -> bool:
    held = st.session_state.get("held_submission")
    if not held:
        return False
    if technician_id and not held.get("technician_id"):
        held["technician_id"] = technician_id.strip()
    held["retry_count"] = held.get("retry_count", 0) + 1
    if held.get("stage") == "route":
        st.session_state.held_submission = None
        return process_turn(
            held["message"],
            [_HeldUpload(image) for image in held["images"]],
            held["technician_id"],
            action=held.get("action", "new_expense"),
            append_user_message=False,
        )
    return _continue_submission(held, retry=True)


def discard_held_submission() -> bool:
    held = st.session_state.get("held_submission")
    if not held:
        return True
    submission_id = held.get("submission_id")
    if submission_id is not None:
        try:
            discard_submission(submission_id)
        except DatabaseError as exc:
            append_chat(
                "assistant",
                user_message(
                    _log_error(exc, operation="discard_submission", submission_id=submission_id)
                ),
            )
            return False
    st.session_state.held_submission = None
    append_chat("assistant", "Discarded the held submission.")
    return True


def retry_held_clarification() -> bool:
    held = st.session_state.get("held_clarification")
    if not held:
        return False
    try:
        pending = list_expenses(status="pending")
    except DatabaseError as exc:
        append_chat("assistant", user_message(_log_error(exc, operation="list_pending")))
        return False
    active = next((item for item in pending if item["id"] == held["expense_id"]), None)
    if active is None:
        st.session_state.held_clarification = None
        append_chat("assistant", "That pending expense is no longer open.")
        return True

    if held.get("stage") == "save":
        amount = Decimal(held["amount"])
        try:
            updated = resolve_pending_expense(
                active["id"],
                amount,
                held["evidence"] or held["message"],
                held["currency"],
            )
        except InvalidSubmissionStateError as exc:
            st.session_state.held_clarification = None
            append_chat(
                "assistant",
                user_message(_log_error(exc, operation="save_clarification")),
            )
            return False
        except DatabaseError as exc:
            append_chat("assistant", user_message(_log_error(exc, operation="save_clarification")))
            return False
        if not updated:
            st.session_state.held_clarification = None
            append_chat("assistant", "That pending expense is no longer open.")
            return True
        st.session_state.held_clarification = None
        try:
            remaining = list_expenses(status="pending")
        except DatabaseError:
            append_chat("assistant", f"Recorded {amount} {held['currency']} for {active['description']}.")
            return True
        response = f"Recorded {amount} {held['currency']} for {active['description']}."
        if remaining:
            response += " " + pending_question(remaining[0])
        append_chat("assistant", response)
        return True

    return _process_pending_answer(held["message"], [active])

