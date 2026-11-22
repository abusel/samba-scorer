import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { tokenStore } from "./client";
import * as api from "./endpoints";
import type { NewGameRequest, SubmitHandRequest, TableShotKind } from "./types";

export const keys = {
  me: ["me"] as const,
  games: ["games"] as const,
  game: (id: string) => ["games", id] as const,
  questions: (gameId: string, wentOutId: string) => ["games", gameId, "questions", wentOutId] as const,
};

// ---- auth -----------------------------------------------------------------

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

// ---- games ----------------------------------------------------------------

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

// ---- scoring a hand -------------------------------------------------------

export const useIdentifyHand = () => useMutation({ mutationFn: (image: File) => api.identifyHand(image) });

export const useAnalyzeTablePhoto = () =>
  useMutation({
    mutationFn: (v: { image: File; kind: TableShotKind; playerId: string | null }) =>
      api.analyzeTablePhoto(v.image, v.kind, v.playerId),
  });

export const useQuestions = (gameId: string, wentOutId: string | null) =>
  useQuery({
    queryKey: keys.questions(gameId, wentOutId ?? ""),
    queryFn: () => api.getQuestions(gameId, wentOutId!),
    enabled: !!wentOutId,
    staleTime: Infinity,
  });

export function useSubmitHand(gameId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { body: SubmitHandRequest; replaceNumber?: number }) =>
      api.submitHand(gameId, v.body, v.replaceNumber),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.games }),
  });
}
