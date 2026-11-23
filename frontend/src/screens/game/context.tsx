import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { Outlet, useParams } from "react-router";
import { ApiError } from "../../api/client";
import * as api from "../../api/endpoints";
import { useGame } from "../../api/hooks";
import type { BoardScan, Game, HandScan, TeamKey } from "../../api/types";
import { ErrorScreen, LoadingScreen } from "../../components/ui";

/** A scan (one rack, or the table) built from one or more photos. */
export interface ScanState<R> {
  /** Set once the first photo has been read; later photos are added to this scan. */
  scanId?: string;
  /** Previews of the photos sent this session, newest last (not kept across reloads). */
  previews: string[];
  status: "reading" | "done" | "error";
  /** The latest reading (kept while a further photo is being read). */
  result?: R;
  error?: { code: string; message: string };
}

export const toShotError = (e: unknown): NonNullable<ScanState<unknown>["error"]> =>
  e instanceof ApiError
    ? { code: e.code, message: e.message }
    : { code: "network_error", message: "Couldn't reach the server. Try again." };

export interface ScoringDraft {
  perfect30: string[];
  wentOut: string | null;
  /** By player id, for everyone still holding cards. */
  hands: Record<string, ScanState<HandScan>>;
  board: (ScanState<BoardScan> & { takenFrom: TeamKey }) | null;
  /** Set once the round is saved, so going back and editing updates that round. */
  savedRound: number | null;
}

const empty = (): ScoringDraft => ({ perfect30: [], wentOut: null, hands: {}, board: null, savedRound: null });

interface Ctx {
  game: Game;
  draft: ScoringDraft;
  update: (fn: (d: ScoringDraft) => ScoringDraft) => void;
  resetDraft: () => void;
}

const GameCtx = createContext<Ctx | null>(null);

export function useGameCtx() {
  const v = useContext(GameCtx);
  if (!v) throw new Error("useGameCtx outside GameLayout");
  return v;
}

/**
 * Loads the game once for every /games/:gameId/* screen and holds the round being scored.
 * The draft is kept in sessionStorage, so a reload (or iOS discarding a backgrounded tab)
 * resumes where the scorer left off; answers to follow-up questions live on the scans
 * server-side.
 */
export function GameLayout() {
  const { gameId = "" } = useParams();
  const game = useGame(gameId);

  if (game.isPending) return <LoadingScreen />;
  if (game.isError) return <ErrorScreen message={game.error.message} />;
  // Keyed so switching games never carries one game's draft into another.
  return <DraftProvider key={gameId} game={game.data} />;
}

function DraftProvider({ game }: { game: Game }) {
  const [draft, setDraft] = useState<ScoringDraft>(() => draftStore.load(game.id) ?? empty());

  // Save on every change; photo previews (object URLs) can't survive a reload, so drop them.
  useEffect(() => draftStore.save(game.id, draft), [game.id, draft]);

  // After a reload, bring each scan up to date: a photo that was being added may have
  // finished server-side while the page was gone.
  const refreshed = useRef(false);
  useEffect(() => {
    if (refreshed.current) return;
    refreshed.current = true;
    const settle = <R,>(cur: ScanState<R> | undefined, result: R): ScanState<R> | undefined =>
      cur && { ...cur, status: "done", result, error: undefined };
    for (const [pid, s] of Object.entries(draft.hands)) {
      if (s.scanId && s.status === "done" && !s.previews.length)
        api.getHandScan(s.scanId).then(
          (r) => setDraft((d) => ({ ...d, hands: { ...d.hands, [pid]: settle(d.hands[pid], r)! } })),
          () => {},
        );
    }
    const b = draft.board;
    if (b?.scanId && b.status === "done" && !b.previews.length)
      api.getBoardScan(b.scanId).then(
        (r) => setDraft((d) => (d.board ? { ...d, board: { ...settle(d.board, r)!, takenFrom: d.board.takenFrom } } : d)),
        () => {},
      );
    // Runs once, against the draft restored on mount.
  }, []);

  // Revoke preview URLs that are no longer referenced.
  const urls = useRef(new Set<string>());
  useEffect(() => {
    const live = new Set([...Object.values(draft.hands), ...(draft.board ? [draft.board] : [])].flatMap((s) => s.previews));
    for (const u of urls.current) if (!live.has(u)) URL.revokeObjectURL(u);
    urls.current = live;
  }, [draft]);
  useEffect(() => () => urls.current.forEach((u) => URL.revokeObjectURL(u)), []);

  const update = useCallback((fn: (d: ScoringDraft) => ScoringDraft) => setDraft(fn), []);
  const resetDraft = useCallback(() => setDraft(empty()), []);

  return (
    <GameCtx.Provider value={{ game, draft, update, resetDraft }}>
      <Outlet />
    </GameCtx.Provider>
  );
}

const INTERRUPTED = { code: "interrupted", message: "The page reloaded before this photo was read. Take it again." };

/** The scoring draft in sessionStorage, one entry per game. */
const draftStore = {
  key: (gameId: string) => `samba.draft.${gameId}`,

  load(gameId: string): ScoringDraft | null {
    try {
      const raw = sessionStorage.getItem(this.key(gameId));
      if (!raw) return null;
      const d = JSON.parse(raw) as ScoringDraft;
      return {
        ...empty(),
        ...d,
        hands: Object.fromEntries(Object.entries(d.hands ?? {}).map(([pid, s]) => [pid, restore(s)])),
        board: d.board ? { ...restore(d.board), takenFrom: d.board.takenFrom } : null,
      };
    } catch {
      return null; // unreadable or storage blocked: start fresh
    }
  },

  save(gameId: string, d: ScoringDraft) {
    try {
      const strip = <S extends ScanState<unknown>>(s: S): S => ({ ...s, previews: [] });
      const stored: ScoringDraft = {
        ...d,
        hands: Object.fromEntries(Object.entries(d.hands).map(([pid, s]) => [pid, strip(s)])),
        board: d.board ? strip(d.board) : null,
      };
      sessionStorage.setItem(this.key(gameId), JSON.stringify(stored));
    } catch {
      /* private mode or storage full: the draft lasts only for this page load */
    }
  },
};

/** A scan restored after a reload: anything mid-read either resumes from its scan or must be retaken. */
function restore<R>(s: ScanState<R>): ScanState<R> {
  const base = { ...s, previews: [] };
  if (s.status !== "reading") return base;
  // A first photo that never came back left no scan to resume; an added photo may have
  // finished server-side, so it's re-fetched (see DraftProvider) and shown as done meanwhile.
  return s.scanId && s.result ? { ...base, status: "done" } : { ...base, status: "error", error: INTERRUPTED };
}
