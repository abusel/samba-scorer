# Samba Score — frontend

Vite + React 19 + TypeScript, Tailwind v4, React Router v7, TanStack Query v5.
Talks to the FastAPI backend in the repo root (see ../README.md); there is no mock layer.

```bash
# in the repo root: start Postgres + the API on :8010
docker compose up -d && uv run alembic upgrade head && uv run uvicorn app.main:app --port 8010

# here
npm install
npm run dev        # http://localhost:5173  (proxies /api → localhost:8010)
npm run build      # typecheck + production build
```

Reading photos needs `ANTHROPIC_API_KEY` in the root `.env`.

Local manual-testing account (dev database only): `e2e-scorer@example.com` /
`local-dev-e2e-2026`. Any `you@example.com`-style address works for a new one; the
backend rejects reserved domains such as `.test`.

## How a round is scored

1. **Deal** — dealer, opening meld (50/90/120/150) and the super-samba choice for the
   round (kept in localStorage until the round is scored).
2. **Perfect 30** — players who cut exactly 30 (100 each to their team).
3. **Went out** — who went out; everyone else still holds a rack.
4. **Racks** — one hand scan per player (`POST /hands`). If the model asks for a closer
   shot, *Add photo* adds to the same scan; the shutter starts over.
5. **Table** — one board scan (`POST /boards`), tagged with whose side each photo is
   taken from. The model's photo requests show as cards with *Take it from X's side*.
6. **Questions** — every scan's follow-up questions (choice / number / card), saved as
   they're answered; follow-ups appear as their parent answers arrive.
7. **Results** — `POST /games/{id}/rounds` (or `PATCH` when editing); the breakdown,
   anything still unknown, warnings, and manual adjustments (e.g. an unopened foot).

## Layout

```
src/
  api/          types (mirror the backend), fetch client, endpoints, React Query hooks
  components/   ui primitives, PlayingCard, PhotoInput, icons
  lib/          card values and codes, game helpers (seating, labels, super-samba choice)
  screens/
    SignIn, Welcome
    setup/      Team1, Team2 (draft held in NewGameLayout; end rule: rounds or target)
    game/       GameLayout (loads game + holds the round being scored), Deal, Results
    score/      Perfect30, WentOut, HandPhotos, TablePhotos, Questions
```

Photos use a plain `<input type="file" accept="image/*">` (no `capture`), so phones show
their own "Take Photo / Photo Library" sheet.
