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
| GET | `/boards/{id}/questions` | follow-up questions + the board with everything known so far |
| POST | `/boards/{id}/answers` | `{answers: {question_id: value \| null}}` → updated questions + board |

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

A board scan reads each team's **open melds** (canastas on one side, sambas on the other),
**scoring piles** (completed melds squared up, only the top card visible: 1000-point
samba / sevens / wild piles, 500-point clean canastas, dirty canastas) and whether it
has a **red-three pile** (red threes are kept in their own squared pile, so the count is
asked, not read).

Every photo carries `taken_from_team` (`A` or `B`): the team whose seat it was taken from.
Partners sit across, so that team is near/far in the photo and the other team is
left/right. That's how the model assigns cards to teams. Clusters it can't attribute
come back in `unassigned` with a location, for the app to ask about.

1. `POST /boards` (multipart: `image`, `taken_from_team`, optional `team_a_name`,
   `team_b_name`). Charged once (`BOARD_SCAN_CREDIT_COST`).
2. If anything is cut off or covered, `status` is `needs_more_photos` and each entry in
   `photo_requests` has `team`, `zone` (`scoring_piles` / `open_melds` / `red_threes` /
   `table`), `shoot_from_team`, the team names, and a ready-to-show `message`, e.g.
   *"The piles along the bottom edge are cut off. Take another photo of Us's scoring
   piles from Us's side of the table."*
3. `POST /boards/{id}/photos` (`image`, `taken_from_team`) is free. The model sees every
   photo so far and merges them, counting each meld and pile once.
4. Stops at `complete`, or at `incomplete` once `BOARD_SCAN_MAX_PHOTOS` is reached; the
   remaining gaps are left for follow-up questions.

### Follow-up questions (no LLM calls)

A pile's contents can't be seen in a photo, so the scan generates questions from the
reading plus the house rules, asking only what the top card can't tell us:

| Pile | Known from the photo + rules | Asked |
|---|---|---|
| 7s canasta | seven 7s | nothing |
| clean canasta | 7 naturals of the top card's rank | rank, only if the top card is unreadable |
| wild canasta | 7 wild cards | jokers (the rest are 2s) |
| dirty canasta | rank from the top card; 7 cards, naturals > wilds | jokers and 2s (1-3 wilds total) |
| samba | suit from the top card | run (4-10 … 8-A) or super samba (4-A, 11 cards) |
| unknown | — | its kind, then that kind's questions |
| red-three pile | whether the team has one | how many red 3s (0 if no pile was seen) |
| unassigned cluster | its location | which team, then its piles' questions |

Each question has an `id`, `prompt` (with team names), `input` (`choice` with `options`,
or `number` with `min`/`max`), an optional `default`, and the current `answer`. Follow-ups
appear as soon as the answer they depend on arrives (answers can be sent together), and
answers that stop applying are dropped. `board` is the resolved board: each pile with
`rank`/`suit`/`run`, `card_count`, `naturals`, `jokers`, `twos` and `resolved`, plus each
team's red-three count. Adding a photo resets the answers. A photo that can't be used is discarded and the scan keeps its
previous reading. Photos are stored in Postgres for now.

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
