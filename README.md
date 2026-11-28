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
| POST | `/hands` | multipart `image`, optional `player_name`, `team` → starts a hand scan |
| POST | `/hands/{id}/photos` | multipart `image` → adds a photo (e.g. a close-up the model asked for) |
| GET | `/hands/{id}` | latest hand reading |
| GET | `/hands/{id}/questions` | the model's questions about specific cards + the hand with answers applied |
| POST | `/hands/{id}/answers` | `{answers: {question_id: value \| null}}` → updated questions + hand |
| POST | `/boards` | multipart `image`, `taken_from_team` → starts a board scan |
| POST | `/boards/{id}/photos` | multipart `image`, `taken_from_team` → adds a photo, re-reads all photos together |
| GET | `/boards/{id}` | latest board reading |
| GET | `/boards/{id}/questions` | follow-up questions + the board with everything known so far |
| POST | `/boards/{id}/answers` | `{answers: {question_id: value \| null}}` → updated questions + board |
| POST | `/games` | teams, players, starting scores, first dealer, `end` (`{type:"rounds",rounds}` or `{type:"target",target}`) |
| GET | `/games`, `/games/{id}` | games with every round's totals, next dealer and opening meld, status, leader |
| POST | `/games/{id}/rounds` | score the next round: board scan, racks by player, who went out, perfect cuts, super-samba round |
| GET / PATCH | `/games/{id}/rounds/{n}` | a round's breakdown / change its scans or inputs (adjustments, etc.) |
| POST | `/scores` | `{board_scan_id, hands: [{scan_id, team?}], round}` → scored round (no LLM call) |
| GET | `/scores/{id}` | the breakdown, recomputed from the scans' current answers |
| PATCH | `/scores/{id}` | replace `hands` and/or `round` (went out, perfect cut, super-samba round, adjustments) |

Every scan endpoint takes one or more photos: repeat the `image` form field to send several, and they're read together in one model call (up to the scan's photo cap).

Any image format Pillow can read is accepted (HEIC and multi-picture MPO JPEGs from iPhones,
JPEG, PNG, WebP, GIF, AVIF, TIFF, ...); anything the model API doesn't take is converted to
JPEG, and photos are rotated/downscaled before being sent to the model.

Errors are always `{"error": {"code", "message", "details?"}}`. Scan errors:

| Status | `code` | Meaning |
|---|---|---|
| 422 | `no_rack_detected` / `no_board_detected` | the photo isn't a rack / a table; `message` says how to retake |
| 422 | `hand_unreadable` / `board_unreadable` | found it but couldn't read the cards |
| 422 | `image_rejected` | model declined the image |
| 400 / 413 | `invalid_image`, `image_too_large` | bad upload |
| 402 | `insufficient_credits` | |
| 404 / 409 | `scan_not_found`, `scan_failed`, `photo_limit_reached`, `photo_upload_conflict` | |
| 422 | `unknown_question`, `invalid_answer` | bad answers |
| 502 / 503 / 500 | `llm_unavailable`, `llm_bad_output`, `llm_rate_limited`, `internal_error` | |

## Scans

Hands and boards are both **scans**: built up from one or more photos, charged once on the
first photo (`HAND_SCAN_CREDIT_COST` / `BOARD_SCAN_CREDIT_COST`, refunded if it can't be
read), with free extra photos up to `HAND_SCAN_MAX_PHOTOS` / `BOARD_SCAN_MAX_PHOTOS`. Each
call sees every photo so far and merges them. A photo that can't be used is discarded and
the scan keeps its previous reading. Photos are stored in Postgres for now.

Alongside its reading, the model has two ways to resolve doubt:

- **Request another photo** → `status: "needs_more_photos"` and `photo_requests` (hands:
  instruction strings; boards: structured, see below). At the photo cap the status becomes
  `incomplete` and questions fill the gaps.
- **Ask a question about one card** → "which card is this?" (with 2-4 candidates) or "how
  many identical cards are stacked here?". These go to the player through the questions
  endpoints and are applied without another model call. "Which card?" is only asked when the
  answer changes the score (points go by rank, plus a 3's colour in a rack), so "A♦ or A♥?"
  never is; an unsure card the model didn't ask about keeps its best reading unless it's a 3.

### Board scans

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
| unassigned cluster | its location | which team, then its piles' and melds' questions |
| open meld | its visible cards | the model's card questions that can change the score; if cut off, a canasta's natural count (no hidden wilds: only dirty canasta piles ask about jokers and 2s) or a samba's lowest and highest card |

Each question has an `id`, a `kind`, `team` and `target` (the card / meld / pile it's
about), a `prompt` (with team names), the model's `reason` when it asked, `input`
(`choice` with `options`; `number` with `min`/`max`; or `card`, a code like `"10H"`, `"KS"`,
`"JOKER"`, with `options` as suggestions), an optional `default`, and the current `answer`. Follow-ups
appear as soon as the answer they depend on arrives (answers can be sent together), and
answers that stop applying are dropped. `board` is the resolved board: each pile and open meld with
`rank`/`suit`, `card_count`, `naturals`, `jokers`, `twos` and `resolved`, plus each team's
red-three count. For hands, `hand` is the card list with answers applied. Adding a photo resets the answers. A photo that can't be used is discarded and the scan keeps its
previous reading. Photos are stored in Postgres for now.

## Scoring

`POST /scores` ties a board scan to the hand scans of the players still holding cards, plus
the round inputs: `super_samba_round`, `went_out` (`"A"`/`"B"`), `perfect_cut`, and
`adjustments` (`[{team, points, note}]`, for anything the photos don't cover, such as an
unopened Foot). Points aren't stored: every read recomputes them from the scans' current
readings and answers, so answering a question updates the score.

House rules (allsamba.com, checked against the table's score sheet), per team per round:

| | Points |
|---|---|
| Closed clean canasta / dirty canasta | 500 / 300 |
| Closed 7s canasta / wild canasta / samba | 2,000 each |
| Closed super samba (super-samba rounds only) | 3,000 |
| Red 3 laid down | 100 each |
| Perfect cut | 100 |
| Going out | 2,000 |
| Cards on the table (piles and open melds) | + face value |
| Cards left in racks | − face value; a red 3 is −100, a black 3 is −5 |

Face values: joker 50, 2 and A 20, K–8 10, 7–4 5. An open samba earns no bonus but its
cards count. In a super-samba round, a team without a closed super samba gets no bonus for
its sambas. Going out needs 5 clean canastas, 1 dirty, 1 7s, 1 wild and 1 samba (+1 super
samba in super-samba rounds); a team marked as going out without them gets a `warning`.

Each team comes back with `bonus_points`, `table_points`, `rack_points` (negative),
`adjustment_points`, `total`, itemized `lines`, and its closed piles. Anything still
unknown is listed in `missing` and counted as 0; `complete` is true once nothing is.
The engine is `app/services/scoring.py` (pure functions, no I/O).

## LLM cost

Model and effort are set per call type (`HAND_LLM_MODEL`/`HAND_LLM_EFFORT`,
`BOARD_LLM_MODEL`/`BOARD_LLM_EFFORT`). Measured on real photos (2026-11-22, list prices):

| Call | Model / effort | Cost | Time | Accuracy on the test photo |
|---|---|---|---|---|
| Hand | Haiku 5.5 / medium (default) | ~$0.001 | ~7 s | all 7 cards |
| Hand | Sonnet 5.5 / medium | ~$0.013 | ~3 s | all 7 cards |
| Hand | Opus 5.5 / medium | ~$0.036 | ~8 s | all 7 cards |
| Board | Opus 5.5 / medium (default) | ~$0.095 | ~27 s | teams right, found the scoring piles |
| Board | Sonnet 5.5 / medium | ~$0.028 | ~7 s | swapped the teams, missed the piles |
| Board | Haiku 5.5 / medium | ~$0.004 | ~31 s | misread several cards |

A scored round (4 racks + 1 board, one photo each) is about $0.10 with the defaults.
Based on one photo of each, so worth re-checking on more tables.

## Frontend

`frontend/` is the phone web app (see `frontend/README.md`); `npm run dev` there proxies
`/api` to this server on :8010.

## Deploy (Railway + Vercel)

**API + Postgres on Railway**
1. New project → *Deploy from GitHub repo* (repo root). It builds the `Dockerfile`
   (`railway.json`), runs `alembic upgrade head`, then serves on `$PORT`; health check `/health`.
2. Add a database: *+ New → Database → PostgreSQL*.
3. API service → *Variables*:
   - `DATABASE_URL` = `${{Postgres.DATABASE_URL}}` (a `postgresql://` URL is fine; the app
     switches it to asyncpg)
   - `JWT_SECRET` = a long random string (`openssl rand -hex 32`)
   - `ANTHROPIC_API_KEY`
   - `CORS_ORIGINS` = your Vercel URL, e.g. `https://samba-scorer.vercel.app` (comma-separate
     several, e.g. a custom domain too)
   - optional: `SIGNUP_BONUS_CREDITS`, `HAND_SCAN_CREDIT_COST`, `BOARD_SCAN_CREDIT_COST`,
     `HAND_LLM_MODEL` / `BOARD_LLM_MODEL` and efforts
4. *Settings → Networking → Generate domain* for the API's public URL.

**Frontend on Vercel**
1. Import the repo; *Root Directory* `frontend` (Vite is detected: `npm run build`, `dist`).
2. Environment variable `VITE_API_URL` = the Railway API URL, e.g.
   `https://samba-scorer-production.up.railway.app`. Redeploy after changing it (it's baked in at build).
3. `frontend/vercel.json` sends every path to `index.html` so deep links work.

Photos are stored in Postgres (`scan_photos`), so watch the database's disk as games pile up.

## Layout

```
app/
  api/            routers (auth, credits, hands, boards, scores)
  llm/            client + error mapping, image prep, one module per LLM call
  services/       credit ledger, LLM job lifecycle, scan flow, follow-up questions, scoring
  models.py       users, credit_transactions, llm_jobs, scans, scan_photos, scores
  cards.py        Rank / Suit / Card
alembic/          migrations
```

Every LLM call is recorded as an `llm_jobs` row (status, model, tokens, result, error).
Today the API runs the job inline; moving to a queue means the API inserts a `pending`
job and a worker runs the same `app.llm.*` function.
