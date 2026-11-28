/** The one place the UI talks to the backend. Screens use the hooks in ./hooks. */
import { request } from "./client";
import type {
  AnswerValue,
  BoardQuestions,
  BoardScan,
  Game,
  HandQuestions,
  HandScan,
  NewGameRequest,
  PileKind,
  Round,
  RoundRequest,
  RoundUpdate,
  TeamKey,
  TokenResponse,
  User,
} from "./types";

const json = (body: unknown, method = "POST"): RequestInit => ({ method, body: JSON.stringify(body) });

function form(fields: Record<string, string | File | File[] | null | undefined>): RequestInit {
  const body = new FormData();
  for (const [k, v] of Object.entries(fields)) {
    if (v == null) continue;
    for (const item of Array.isArray(v) ? v : [v]) body.append(k, item); // repeated field = several photos
  }
  return { method: "POST", body };
}

// ---- auth -------------------------------------------------------------------

export const login = (email: string, password: string): Promise<TokenResponse> =>
  request("/auth/login", json({ email, password }));

export const register = (email: string, password: string): Promise<TokenResponse> =>
  request("/auth/register", json({ email, password }));

export const me = (): Promise<User> => request("/me");

// ---- games ------------------------------------------------------------------

export const listGames = (): Promise<Game[]> => request("/games");
export const getGame = (id: string): Promise<Game> => request(`/games/${id}`);
export const createGame = (body: NewGameRequest): Promise<Game> => request("/games", json(body));

export const getRound = (gameId: string, n: number): Promise<Round> => request(`/games/${gameId}/rounds/${n}`);
export const createRound = (gameId: string, body: RoundRequest): Promise<Round> =>
  request(`/games/${gameId}/rounds`, json(body));
export const updateRound = (gameId: string, n: number, body: RoundUpdate): Promise<Round> =>
  request(`/games/${gameId}/rounds/${n}`, json(body, "PATCH"));

// ---- hand scans (one player's rack) ------------------------------------------

export const startHandScan = (images: File[], playerName: string, team: TeamKey): Promise<HandScan> =>
  request("/hands", form({ image: images, player_name: playerName, team }));

export const getHandScan = (scanId: string): Promise<HandScan> => request(`/hands/${scanId}`);

export const addHandPhotos = (scanId: string, images: File[]): Promise<HandScan> =>
  request(`/hands/${scanId}/photos`, form({ image: images }));

/** Re-read a scan with the player's note about what the reading got wrong. */
export const sendHandFeedback = (scanId: string, note: string): Promise<HandScan> =>
  request(`/hands/${scanId}/feedback`, json({ note }));

export const sendBoardFeedback = (scanId: string, note: string): Promise<BoardScan> =>
  request(`/boards/${scanId}/feedback`, json({ note }));

export const getHandQuestions = (scanId: string): Promise<HandQuestions> => request(`/hands/${scanId}/questions`);

export const answerHand = (scanId: string, answers: Record<string, AnswerValue | null>): Promise<HandQuestions> =>
  request(`/hands/${scanId}/answers`, json({ answers }));

// ---- board scans (the table) ----------------------------------------------------

export const startBoardScan = (
  images: File[],
  takenFromTeam: TeamKey,
  teamNames: [string, string],
): Promise<BoardScan> =>
  request(
    "/boards",
    form({ image: images, taken_from_team: takenFromTeam, team_a_name: teamNames[0], team_b_name: teamNames[1] }),
  );

export const getBoardScan = (scanId: string): Promise<BoardScan> => request(`/boards/${scanId}`);

export const addBoardPhotos = (scanId: string, images: File[], takenFromTeam: TeamKey): Promise<BoardScan> =>
  request(`/boards/${scanId}/photos`, form({ image: images, taken_from_team: takenFromTeam }));

/** Correct the kind of scoring piles the reading got wrong, e.g. {"A.p0": "clean"}. */
export const correctPiles = (scanId: string, kinds: Record<string, PileKind>): Promise<BoardScan> =>
  request(`/boards/${scanId}/piles`, json({ kinds }, "PUT"));

export const getBoardQuestions = (scanId: string): Promise<BoardQuestions> => request(`/boards/${scanId}/questions`);

export const answerBoard = (scanId: string, answers: Record<string, AnswerValue | null>): Promise<BoardQuestions> =>
  request(`/boards/${scanId}/answers`, json({ answers }));
