import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { Outlet, useParams } from "react-router";
import { ApiError } from "../../api/client";
import { useGame } from "../../api/hooks";
import type { Game, IdentifyHandResponse, QuestionAnswers, TablePhotoAnalysis } from "../../api/types";
import { ErrorScreen, LoadingScreen } from "../../components/ui";

/** One uploaded photo and what the backend made of it. */
export interface Shot<R> {
  file: File;
  previewUrl: string;
  status: "reading" | "done" | "error";
  result?: R;
  error?: { code: string; message: string };
}

export const toShotError = (e: unknown): NonNullable<Shot<unknown>["error"]> =>
  e instanceof ApiError
    ? { code: e.code, message: e.message }
    : { code: "network_error", message: "Couldn't reach the server. Try again." };

export interface ScoringDraft {
  perfect30: string[];
  wentOut: string | null;
  /** By player id, for everyone still holding cards. */
  hands: Record<string, Shot<IdentifyHandResponse>>;
  /** "board" or a player id (their scoring pile). */
  table: Record<string, Shot<TablePhotoAnalysis>>;
  answers: QuestionAnswers;
  /** Set once tallied, so Results → Edit re-tallies the same hand. */
  submittedHand: number | null;
}

const empty = (): ScoringDraft => ({
  perfect30: [],
  wentOut: null,
  hands: {},
  table: {},
  answers: {},
  submittedHand: null,
});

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
 * Loads the game once for every /games/:gameId/* screen and holds the
 * in-progress hand. The draft is in memory only (it holds File objects).
 */
export function GameLayout() {
  const { gameId = "" } = useParams();
  const game = useGame(gameId);
  const [draft, setDraft] = useState<ScoringDraft>(empty);

  // Revoke preview URLs that are no longer referenced.
  const urls = useRef(new Set<string>());
  useEffect(() => {
    const live = new Set([...Object.values(draft.hands), ...Object.values(draft.table)].map((s) => s.previewUrl));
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
