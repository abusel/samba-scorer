/**
 * API shapes. Auth, credits and identify-hand mirror app/schemas.py exactly.
 * Games / hands / table photos / questions don't exist on the backend yet; those
 * shapes are this UI's proposal and will change when the endpoints land.
 */

// ---- Mirrors the backend --------------------------------------------------

export type Rank = "A" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" | "10" | "J" | "Q" | "K" | "JOKER";
export type Suit = "hearts" | "diamonds" | "clubs" | "spades";

export interface IdentifiedCard {
  rank: Rank;
  suit: Suit | null;
  confidence: "high" | "low";
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
}

export interface User {
  id: string;
  email: string;
  is_admin: boolean;
  credit_balance: number;
  created_at: string;
}

export interface IdentifyHandResponse {
  job_id: string;
  cards: IdentifiedCard[];
  card_count: number;
  low_confidence_count: number;
  notes: string | null;
  credits_charged: number;
  credit_balance: number;
}

/** Every backend error body is `{"error": {...}}`. */
export interface ApiErrorBody {
  error: { code: string; message: string; details?: unknown };
}

// ---- Proposed (no backend yet) -------------------------------------------

export interface Player {
  id: string;
  name: string;
}

export interface Team {
  id: string;
  name: string;
  /** Score carried in when picking up a game midway; 0 for a fresh game. */
  starting_score: number;
  players: [Player, Player];
}

export interface TeamTotals {
  sambas: number;
  canastas: number;
  melded_cards: number;
  going_out: number;
  perfect_30: number;
  left_in_hand: number;
  total: number;
}

export interface HandResult {
  id: string;
  number: number;
  dealer_id: string;
  went_out_player_id: string;
  went_out_with_samba: boolean;
  perfect_30_player_ids: string[];
  /** Keyed by team id. */
  totals: Record<string, TeamTotals>;
  created_at: string;
}

export interface Game {
  id: string;
  target_score: number;
  teams: [Team, Team];
  first_dealer_id: string;
  hands: HandResult[];
  status: "active" | "finished";
  created_at: string;
}

export interface NewGameRequest {
  teams: [
    { name: string; starting_score: number; player_names: [string, string] },
    { name: string; starting_score: number; player_names: [string, string] },
  ];
  /** Index into the seating order [t1p1, t1p2, t2p1, t2p2]. */
  first_dealer_index: number;
}

export type TableShotKind = "board" | "scoring_pile";

export interface TablePhotoAnalysis {
  id: string;
  kind: TableShotKind;
  player_id: string | null;
  /** Short human summary, e.g. "11 melds found". */
  summary: string;
}

export type FollowUpQuestion =
  | {
      id: string;
      kind: "count";
      team_id: string;
      context: string;
      prompt: string;
      min: number;
      max: number;
      default: number;
      unit: [singular: string, plural: string];
      /**
       * Hint template. `{n}` = current value, `{rest}` = max - n, and
       * `{n:one|many}` / `{rest:one|many}` pick a phrase by plurality.
       */
      note: string | null;
    }
  | {
      id: string;
      kind: "choice";
      team_id: string;
      context: string;
      prompt: string;
      options: { value: string; label: string }[];
      default: string;
      note: string | null;
    };

export type QuestionAnswers = Record<string, number | string>;

export interface SubmitHandRequest {
  went_out_player_id: string;
  perfect_30_player_ids: string[];
  /** identify-hand job id per player still holding cards. */
  hand_job_ids: Record<string, string>;
  table_photo_ids: string[];
  answers: QuestionAnswers;
}
