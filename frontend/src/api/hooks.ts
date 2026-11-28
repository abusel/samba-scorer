import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { tokenStore } from "./client";
import * as api from "./endpoints";
import type {
  AnswerValue,
  BoardScan,
  HandScan,
  NewGameRequest,
  PileKind,
  Round,
  RoundRequest,
  RoundUpdate,
  TeamKey,
} from "./types";

export const keys = {
  me: ["me"] as const,
  games: ["games"] as const,
  game: (id: string) => ["games", id] as const,
  round: (gameId: string, n: number) => ["games", gameId, "rounds", n] as const,
  handQuestions: (scanId: string) => ["scans", scanId, "questions"] as const,
  boardQuestions: (scanId: string) => ["scans", scanId, "questions"] as const,
};

// ---- auth -------------------------------------------------------------------

export function useMe() {
  return useQuery({
    queryKey: keys.me,
    queryFn: api.me,
    enabled: !!tokenStore.get(),
    retry: false,
    staleTime: 60_000,
  });
}

export function useAuth(mode: "sign-in" | "register") {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ email, password }: { email: string; password: string }) =>
      mode === "sign-in" ? api.login(email, password) : api.register(email, password),
    onSuccess: async (token) => {
      tokenStore.set(token.access_token);
      await qc.invalidateQueries({ queryKey: keys.me });
    },
  });
}

export function useSignOut() {
  const qc = useQueryClient();
  return () => {
    tokenStore.set(null);
    qc.clear();
  };
}

// ---- games ------------------------------------------------------------------

export const useGames = () => useQuery({ queryKey: keys.games, queryFn: api.listGames });

export const useGame = (id: string) => useQuery({ queryKey: keys.game(id), queryFn: () => api.getGame(id) });

export function useCreateGame() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: NewGameRequest) => api.createGame(body),
    onSuccess: (game) => {
      qc.setQueryData(keys.game(game.id), game);
      void qc.invalidateQueries({ queryKey: keys.games, exact: true });
    },
  });
}

export const useRound = (gameId: string, n: number) =>
  useQuery({ queryKey: keys.round(gameId, n), queryFn: () => api.getRound(gameId, n) });

/** Create a round, or update it when `number` is given; keeps the game and round caches fresh. */
export function useSaveRound(gameId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { number?: number; body: RoundRequest | RoundUpdate }) =>
      v.number ? api.updateRound(gameId, v.number, v.body) : api.createRound(gameId, v.body as RoundRequest),
    onSuccess: (round: Round) => {
      qc.setQueryData(keys.round(gameId, round.number), round);
      qc.setQueryData(keys.game(gameId), round.game);
      void qc.invalidateQueries({ queryKey: keys.games, exact: true });
    },
  });
}

// ---- scans ------------------------------------------------------------------

export const useStartHandScan = () =>
  useMutation({
    mutationFn: (v: { images: File[]; playerName: string; team: TeamKey }) =>
      api.startHandScan(v.images, v.playerName, v.team),
  });

export const useAddHandPhotos = () =>
  useMutation({ mutationFn: (v: { scanId: string; images: File[] }) => api.addHandPhotos(v.scanId, v.images) });

export const useStartBoardScan = () =>
  useMutation({
    mutationFn: (v: { images: File[]; takenFromTeam: TeamKey; teamNames: [string, string] }) =>
      api.startBoardScan(v.images, v.takenFromTeam, v.teamNames),
  });

export const useAddBoardPhotos = () =>
  useMutation({
    mutationFn: (v: { scanId: string; images: File[]; takenFromTeam: TeamKey }) =>
      api.addBoardPhotos(v.scanId, v.images, v.takenFromTeam),
  });

export function useCorrectPiles(scanId: string | undefined) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (kinds: Record<string, PileKind>) => api.correctPiles(scanId!, kinds),
    // Corrections change which follow-up questions exist.
    onSuccess: () => qc.invalidateQueries({ queryKey: ["scans", scanId, "questions"] }),
  });
}

/** Re-read a scan with the player's note; its questions are refetched afterwards. */
export function useScanFeedback<K extends "hand" | "board">(kind: K, scanId: string | undefined) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (note: string) =>
      (kind === "hand" ? api.sendHandFeedback(scanId!, note) : api.sendBoardFeedback(scanId!, note)) as Promise<
        K extends "hand" ? HandScan : BoardScan
      >,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["scans", scanId, "questions"] }),
  });
}

export const useHandQuestions = (scanId: string) =>
  useQuery({ queryKey: keys.handQuestions(scanId), queryFn: () => api.getHandQuestions(scanId) });

export const useBoardQuestions = (scanId: string | undefined) =>
  useQuery({
    queryKey: keys.boardQuestions(scanId ?? ""),
    queryFn: () => api.getBoardQuestions(scanId!),
    enabled: !!scanId,
  });

/** Answer a scan's questions; the response (with any follow-ups) replaces the cached list. */
export function useAnswer(kind: "hand" | "board", scanId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (answers: Record<string, AnswerValue | null>) =>
      kind === "hand" ? api.answerHand(scanId, answers) : api.answerBoard(scanId, answers),
    onSuccess: (data) => qc.setQueryData(["scans", scanId, "questions"], data),
  });
}
