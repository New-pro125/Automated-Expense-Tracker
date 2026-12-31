# Tareeq Expense Chat

A Streamlit chat app that extracts technician expenses from messages and receipt images. It uses Gemini through Pydantic AI and saves expense records in a local SQLite database.

Clear amounts are saved immediately. Expenses with unclear or missing amounts remain pending until the technician supplies one explicit positive amount.

## Requirements

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/)
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey)

## Setup

From this folder, install the dependencies:

```sh
uv sync
```

Create a `.env` file in this folder and add your Gemini key:

```dotenv
GOOGLE_API_KEY=your_google_api_key
```

Then start the app:

```sh
uv run streamlit run main.py
```

The local database is created as `expenses.db` in this folder by default.

## Use

In the **Chat** tab, send an expense message, attach receipt images, or do both. The app can extract multiple expenses from one submission. The **Saved expenses** tab lists completed expenses and expenses waiting for an amount.

When an amount is uncertain, the app keeps that expense pending and asks for the amount. Gemini reads the technician's reply and returns an amount only when it identifies one distinct, explicit, positive amount, with a phrase from the reply as evidence. Ambiguous replies stay pending; the app does not calculate or guess an amount.

Receipt images must be JPG, PNG, or WEBP. Attach up to five images per message, with a limit of 10 MB per image and 30 MB total. Images are sent to Gemini for extraction and are not stored in SQLite. Text messages have no character limit.

If extraction fails, nothing is saved and the app asks the technician to retry. If a database write fails after extraction, the drafts remain in the current Streamlit session and can be saved with **Retry saving expenses**.

## Configuration

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `GOOGLE_API_KEY` | Yes | — | Gemini API key |
| `MODEL` | No | `gemini-flash-latest` | Pydantic AI Google model name |
| `DATABASE_PATH` | No | `expenses.db` | SQLite file path; relative paths are resolved from this folder |
| `LANGFUSE_PUBLIC_KEY` | No | — | Enables Langfuse tracing when set with the secret key |
| `LANGFUSE_SECRET_KEY` | No | — | Langfuse secret key |
| `LANGFUSE_BASE_URL` | No | `https://cloud.langfuse.com` | Langfuse host |

Langfuse is optional. Tracing excludes chat text, receipt images, and extracted expense content. If tracing is not configured or unavailable, expense processing remains available.

## Project files

- `main.py` — Streamlit page layout and app startup
- `chat_flow.py` — expense submission, model-based amount clarification, and retry flow
- `views.py` — chat and saved-expense rendering
- `uploads.py` — receipt image limits and preparation
- `agent.py` — Gemini extraction and amount clarification
- `models.py` — typed results and amount state rules
- `storage.py` — SQLite persistence
- `monitoring.py` — optional Langfuse tracing
- `prompts.py` — expense extraction instructions
- `config.py` — environment settings and upload limits
