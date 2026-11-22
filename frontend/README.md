# Samba Score — frontend

Vite + React 19 + TypeScript, Tailwind v4, React Router v7, TanStack Query v5.
UI only for now: every call is served by an in-memory mock (persisted to localStorage).

```bash
npm install
npm run dev        # http://localhost:5173  (proxies /api → localhost:8010)
npm run build      # typecheck + production build
```

## Mock vs real backend

All network access goes through `src/api/endpoints.ts`; screens only use the hooks in
`src/api/hooks.ts`.

- `VITE_USE_MOCKS=false` sends the endpoints that exist today (`/auth/login`,
  `/auth/register`, `/me`, `/hands/identify`) to FastAPI.
- Games, table photos, follow-up questions and hand scoring are **mock only**
  (`TODO(backend)` in `endpoints.ts`); their proposed shapes are in `src/api/types.ts`.

Mock tricks: in the mock, any email + 8-char password registers; a photo named `*blurry*`
returns `hand_unreadable`, `*table*` returns `no_rack_detected`.

## Layout

```
src/
  api/          types, fetch client, endpoints (mock switch), React Query hooks, mock/
  components/   ui primitives, PlayingCard, PhotoInput, icons
  lib/          card values, game helpers (seating, dealer rotation, scores)
  screens/
    SignIn, Welcome
    setup/      Team1, Team2 (draft held in NewGameLayout)
    game/       GameLayout (loads game + holds the in-progress hand), Deal, Results
    score/      Perfect30, WentOut, HandPhotos, TablePhotos, Questions
```

Photos use a plain `<input type="file" accept="image/*">` (no `capture`), so phones show
their own "Take Photo / Photo Library" sheet.
