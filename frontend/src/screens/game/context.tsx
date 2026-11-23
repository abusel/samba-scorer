import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { Outlet, useParams } from "react-router";
import { ApiError } from "../../api/client";
import { useGame } from "../../api/hooks";
import type { BoardScan, Game, HandScan, TeamKey } from "../../api/types";
import { ErrorScreen, LoadingScreen } from "../../components/ui";

/** A scan (one rack, or the table) built from one or more photos. */
export interface ScanState<R> {
  /** Set once the first photo has been read; later photos are added to this scan. */
  scanId?: string;
  /** Previews of the photos sent, newest last. */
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
 * Loads the game once for every /games/:gameId/* screen and holds the round being
 * scored. The draft is in memory only (photo previews are object URLs); answers to
 * follow-up questions are saved on the scans server-side as they're given.
 */
export function GameLayout() {
  const { gameId = "" } = useParams();
  const game = useGame(gameId);
  const [draft, setDraft] = useState<ScoringDraft>(empty);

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

  if (game.isPending) return <LoadingScreen />;
  if (game.isError) return <ErrorScreen message={game.error.message} />;

  return (
    <GameCtx.Provider value={{ game: game.data, draft, update, resetDraft }}>
      <Outlet />
    </GameCtx.Provider>
  );
}
