from pydantic_ai.exceptions import (
    ModelAuthenticationError,
    ModelConnectionError,
    ModelRateLimitError,
    ModelServerError,
    ModelTimeoutError,
    ModelUnavailableError,
    UnexpectedModelBehavior,
)


class AppError(Exception):
    """An error with a safe message for the app user."""


class ConfigurationError(AppError):
    pass


class InvalidImageError(AppError):
    pass


class DatabaseError(AppError):
    pass


class MissingTechnicianIDError(AppError):
    pass


class InvalidSubmissionStateError(AppError):
    pass


class EvidenceMismatchError(AppError):
    pass


class ModelAuthenticationAppError(AppError):
    pass


class ModelBusyError(AppError):
    pass


class ModelTimeoutAppError(AppError):
    pass


class ModelOutputError(AppError):
    pass


class ModelServiceError(AppError):
    pass


_TRANSIENT_PROVIDER_ERRORS = (
    ModelRateLimitError,
    ModelConnectionError,
    ModelServerError,
    ModelTimeoutError,
    ModelUnavailableError,
)


def _with_cause(app_error: AppError, cause: Exception) -> AppError:
    app_error.__cause__ = cause
    return app_error


def classify_model_error(error: Exception) -> AppError:
    if isinstance(error, AppError):
        return error
    if isinstance(error, ModelAuthenticationError):
        return _with_cause(ModelAuthenticationAppError(), error)
    if isinstance(error, ModelRateLimitError):
        return _with_cause(ModelBusyError(), error)
    if isinstance(error, (ModelTimeoutError, TimeoutError)):
        return _with_cause(ModelTimeoutAppError(), error)
    if isinstance(error, _TRANSIENT_PROVIDER_ERRORS):
        return _with_cause(ModelBusyError(), error)
    if isinstance(error, UnexpectedModelBehavior):
        return _with_cause(ModelOutputError(), error)
    return _with_cause(ModelServiceError(), error)


def is_transient_model_error(error: Exception) -> bool:
    return isinstance(error, _TRANSIENT_PROVIDER_ERRORS) or isinstance(
        error, (TimeoutError, ConnectionError)
    )


def user_message(error: AppError) -> str:
    if isinstance(error, ConfigurationError):
        return "The Gemini API key is missing. Add it to the local .env file, then retry."
    if isinstance(error, InvalidImageError):
        return str(error)
    if isinstance(error, MissingTechnicianIDError):
        return "Enter a Technician ID in the sidebar before submitting an expense."
    if isinstance(error, InvalidSubmissionStateError):
        return "This submission can no longer be saved. Review Saved expenses or start a new submission."
    if isinstance(error, DatabaseError):
        return "The local database is unavailable. Retry the action after the database is available."
    if isinstance(error, EvidenceMismatchError):
        return "I could not match one clear amount to your reply. Please restate one amount or skip this expense."
    if isinstance(error, ModelAuthenticationAppError):
        return "Gemini rejected the API key. Check the local configuration, then retry."
    if isinstance(error, ModelBusyError):
        return "Gemini is busy. Your submission is kept for retry; please try again shortly."
    if isinstance(error, ModelTimeoutAppError):
        return "Gemini timed out. Your submission is kept for retry; please try again shortly."
    if isinstance(error, ModelOutputError):
        return "Gemini returned an unusable result. Your submission is kept for retry."
    return "The expense service could not process this submission. It is kept for retry."
