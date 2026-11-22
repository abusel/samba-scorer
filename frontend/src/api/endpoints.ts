/**
 * The one place the UI talks to the backend. Hooks call these; flip
 * VITE_USE_MOCKS=false to send the endpoints that exist today to FastAPI.
 */
import { request, USE_MOCKS } from "./client";
import * as mock from "./mock";
import type {
  FollowUpQuestion,
  Game,
  HandResult,
  IdentifyHandResponse,
  NewGameRequest,
  SubmitHandRequest,
  TablePhotoAnalysis,
  TableShotKind,
  TokenResponse,
  User,
} from "./types";

const json = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

// ---- exist on the backend ---------------------------------------------------

export const login = (email: string, password: string): Promise<TokenResponse> =>
  USE_MOCKS ? mock.login(email, password) : request("/auth/login", json({ email, password }));

export const register = (email: string, password: string): Promise<TokenResponse> =>
  USE_MOCKS ? mock.register(email, password) : request("/auth/register", json({ email, password }));

export const me = (): Promise<User> => (USE_MOCKS ? mock.me() : request("/me"));

export function identifyHand(image: File): Promise<IdentifyHandResponse> {
  if (USE_MOCKS) return mock.identifyHand(image);
  const form = new FormData();
  form.append("image", image);
  return request("/hands/identify", { method: "POST", body: form });
}

// ---- TODO(backend): not built yet, mock only ---------------------------------

export const listGames = (): Promise<Game[]> => mock.listGames();
export const getGame = (id: string): Promise<Game> => mock.getGame(id);
export const createGame = (body: NewGameRequest): Promise<Game> => mock.createGame(body);

export const analyzeTablePhoto = (image: File, kind: TableShotKind, playerId: string | null): Promise<TablePhotoAnalysis> =>
  mock.analyzeTablePhoto(image, kind, playerId);

export const getQuestions = (gameId: string, wentOutPlayerId: string): Promise<FollowUpQuestion[]> =>
  mock.getQuestions(gameId, wentOutPlayerId);

export const submitHand = (gameId: string, body: SubmitHandRequest, replaceNumber?: number): Promise<HandResult> =>
  mock.submitHand(gameId, body, replaceNumber);
