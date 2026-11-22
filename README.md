# Samba Scorer — backend

FastAPI + Pydantic v2 + SQLAlchemy 2 (async) + Postgres + Alembic. LLM calls use the
Anthropic SDK (`claude-opus-5-5`, structured outputs into Pydantic models).

## Setup

```bash
cp .env.example .env            # then set JWT_SECRET and ANTHROPIC_API_KEY
docker compose up -d            # Postgres on localhost:5440 (+ samba_test DB for tests)
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8010
```

API docs: http://localhost:8010/docs

Admin bootstrap (no payments yet, credits are granted manually):

```bash
uv run python -m app.cli make-admin you@example.com
uv run python -m app.cli grant you@example.com 100
```

## Tests

```bash
uv run pytest        # needs the docker Postgres; the LLM is faked
uv run ruff check .
```

## API (prefix `/api/v1`)

| Method | Path | Notes |
|---|---|---|
| POST | `/auth/register` | `{email, password}` → bearer token. Grants `SIGNUP_BONUS_CREDITS`. |
| POST | `/auth/login` | `{email, password}` → bearer token |
| GET | `/me` | current user + credit balance |
| GET | `/credits` | balance + ledger |
| POST | `/admin/credits/grant` | admin only, `{email, amount, note?}` |
| POST | `/hands/identify` | multipart `image` (HEIC, JPEG, PNG, WebP, GIF) → cards on the player's rack |
| POST | `/boards` | multipart `image` → starts a board scan, returns melds read so far |
| POST | `/boards/{id}/photos` | multipart `image` → adds a photo, re-reads all photos together |
| GET | `/boards/{id}` | latest board reading |

Errors are always `{"error": {"code", "message", "details?"}}`.

`/hands/identify` outcomes:

| Status | `code` | Meaning |
|---|---|---|
| 200 | — | `cards[]` (`rank`, `suit`, `confidence`), `card_count`, `low_confidence_count`, `notes` |
| 422 | `no_rack_detected` | no rack/hand in the photo; `message` says how to retake |
| 422 | `hand_unreadable` | rack found but cards can't be read |
| 422 | `image_rejected` | model declined the image |
| 400 / 413 | `invalid_image`, `unsupported_image_type`, `image_too_large` | bad upload |
| 402 | `insufficient_credits` | |
| 502 / 503 / 500 | `llm_unavailable`, `llm_bad_output`, `llm_rate_limited`, `internal_error` | |

iPhone HEIC photos are converted to JPEG (and downscaled/rotated as needed) before
being sent to the model.

Credits are charged before the LLM call (cost = `IDENTIFY_HAND_CREDIT_COST`) and refunded
automatically on any non-200 outcome.

## Board scans

One photo often can't show the whole table, so a board scan is built up from several:

1. `POST /boards` with the first photo. The scan is charged once (`BOARD_SCAN_CREDIT_COST`).
2. If melds are cut off or covered, `status` is `needs_more_photos` and `missing_areas` says
   what's missing and where to take the next photo.
3. `POST /boards/{id}/photos` with the next photo (free). The model sees every photo so far
   and merges them, counting each physical meld once.
4. Stops at `complete`, or at `incomplete` once `BOARD_SCAN_MAX_PHOTOS` is reached; the
   remaining gaps are left for follow-up questions.

The reading groups melds into `areas` (clusters on the table, labelled A, B, ...). Each meld
has `kind` (`canasta` / `samba` / `wild_canasta` / `unclear`), `rank` or `suit`, its visible
`cards`, and `stacked` / `cut_off` flags. Which team owns an area isn't knowable from a
photo, so that's a follow-up question. A photo that can't be used is discarded and the
scan keeps its previous reading. Photos are stored in Postgres for now.

## Layout

```
app/
  api/            routers (auth, credits, hands, boards)
  llm/            client + error mapping, image prep, one module per LLM call
  services/       credit ledger (atomic charge/grant), LLM job lifecycle
  models.py       users, credit_transactions, llm_jobs, board_scans, board_scan_photos
  cards.py        Rank / Suit / Card
alembic/          migrations
```

Every LLM call is recorded as an `llm_jobs` row (status, model, tokens, result, error).
Today the API runs the job inline; moving to a queue means the API inserts a `pending`
job and a worker runs the same `app.llm.*` function.
