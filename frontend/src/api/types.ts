/**
 * API shapes. Each mirrors a response or request model in the FastAPI backend
 * (app/schemas.py, app/api/*.py, app/services/*.py); keep them in step.
 */

// ---- cards ------------------------------------------------------------------

export type Rank = "A" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" | "10" | "J" | "Q" | "K" | "JOKER";
export type Suit = "hearts" | "diamonds" | "clubs" | "spades";
export type TeamKey = "A" | "B";

export interface Card {
  rank: Rank;
  /** null for jokers, or a card whose suit couldn't be seen. */
  suit: Suit | null;
}

/** A card as read from a photo. */
export interface ReadCard extends Card {
  confidence: "high" | "low";
}

/** A card with the player's answers applied. */
export interface ResolvedCard extends Card {
  answered: boolean;
}

// ---- auth -------------------------------------------------------------------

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

/** Every backend error body is `{"error": {...}}`. */
export interface ApiErrorBody {
  error: { code: string; message: string; details?: unknown };
}

// ---- follow-up questions ------------------------------------------------------

export type AnswerValue = number | string;

export interface QuestionOption {
  value: string;
  label: string;
}

export interface Question {
  id: string;
  kind: string;
  team: TeamKey | null;
  /** What it's about: a card ("c3", "A.m1.c2"), a meld ("A.m1"), a pile ("A.p0"), or null. */
  target: string | null;
  prompt: string;
  /** Why the model asked, when it did. */
  reason: string | null;
  /** choice: one of `options`. number: whole number in [min, max]. card: a code like "10H" or "JOKER". */
  input: "choice" | "number" | "card";
  options: QuestionOption[] | null;
  min: number | null;
  max: number | null;
  default: AnswerValue | null;
  answer: AnswerValue | null;
}

// ---- scans ----------------------------------------------------------------

export type ScanStatus = "complete" | "needs_more_photos" | "incomplete";

export interface HandScan {
  scan_id: string;
  status: ScanStatus;
  photo_count: number;
  max_photos: number;
  can_add_photo: boolean;
  player_name: string | null;
  team: TeamKey | null;
  cards: ReadCard[];
  card_count: number;
  low_confidence_count: number;
  /** What's unclear and how to take the next photo. */
  photo_requests: string[];
  questions_remaining: number;
  notes: string | null;
  credit_balance: number;
}

export interface HandQuestions {
  scan_id: string;
  scan_status: ScanStatus;
  questions: Question[];
  remaining: number;
  hand: { cards: ResolvedCard[]; card_count: number; complete: boolean };
}

export type MeldKind = "canasta" | "samba" | "wild_canasta" | "unclear";
export type PileCategory = "samba" | "sevens" | "wild" | "clean" | "dirty" | "unknown";
export type Zone = "open_melds" | "scoring_piles" | "red_threes" | "table";

export interface Meld {
  kind: MeldKind;
  rank: Rank | null;
  suit: Suit | null;
  cards: ReadCard[];
  cut_off: boolean;
  photos: number[];
}

export interface Pile {
  category: PileCategory;
  top_card: ReadCard | null;
  cut_off: boolean;
  photos: number[];
}

export interface TeamCards {
  open_melds: Meld[];
  scoring_piles: Pile[];
  red_three_pile: { cut_off: boolean; photos: number[] } | null;
}

export interface BoardTeam extends TeamCards {
  key: TeamKey;
  name: string;
}

export interface PhotoRequest {
  team: TeamKey | null;
  zone: Zone;
  shoot_from_team: TeamKey | null;
  reason: string;
  team_name: string | null;
  shoot_from_team_name: string | null;
  /** Ready to show, e.g. "… Take another photo of Us's scoring piles from Us's side of the table." */
  message: string;
}

export type PileKind = "samba" | "sevens" | "wild" | "clean" | "dirty";

export interface PileOut {
  /** e.g. "A.p0"; used to correct its kind. */
  ref: string;
  category: PileCategory | null;
  top_card: ReadCard | null;
  cut_off: boolean;
  /** The player changed the kind the photo reading gave it. */
  corrected: boolean;
}

/** A team's closed piles at a glance, so a misread is easy to spot and fix. */
export interface ScoringSummary {
  key: TeamKey;
  name: string;
  counts: Record<"sevens" | "wild" | "samba" | "clean" | "dirty" | "unknown", number>;
  red_three_pile: boolean;
  piles: PileOut[];
}

export interface BoardScan {
  scan_id: string;
  status: ScanStatus;
  photo_count: number;
  max_photos: number;
  can_add_photo: boolean;
  teams: [BoardTeam, BoardTeam];
  unassigned: (TeamCards & { location: string })[];
  photo_requests: PhotoRequest[];
  /** Scoring areas that don't follow the table's layout, e.g. a black-topped clean pile. */
  layout_issues: string[];
  /** Each team's closed piles by kind, with corrections applied. */
  scoring: [ScoringSummary, ScoringSummary];
  questions_remaining: number;
  notes: string | null;
  credit_balance: number;
}

export interface BoardQuestions {
  scan_id: string;
  scan_status: ScanStatus;
  questions: Question[];
  remaining: number;
}

// ---- scoring ----------------------------------------------------------------

export type LineKind =
  | "pile_bonus"
  | "red_threes"
  | "perfect_cut"
  | "going_out"
  | "table_cards"
  | "rack_cards"
  | "adjustment";

export interface LineItem {
  kind: LineKind;
  label: string;
  points: number;
}

export interface TeamScore {
  key: TeamKey;
  name: string;
  bonus_points: number;
  table_points: number;
  rack_points: number;
  adjustment_points: number;
  total: number;
  lines: LineItem[];
  closed: Record<string, number>;
  can_go_out: boolean;
  missing: string[];
}

export interface Adjustment {
  team: TeamKey;
  points: number;
  note: string;
}

export interface RoundInputs {
  super_samba_round: boolean;
  went_out: TeamKey | null;
  perfect_cuts: { team: TeamKey; player: string | null }[];
  adjustments: Adjustment[];
}

export interface ScoreBreakdown {
  score_id: string;
  board_scan_id: string;
  hands: { scan_id: string; team: TeamKey; player_name: string | null }[];
  round: RoundInputs;
  teams: [TeamScore, TeamScore];
  /** Nothing below is unknown any more. */
  complete: boolean;
  missing: string[];
  warnings: string[];
}

// ---- games ------------------------------------------------------------------

export interface Player {
  id: string;
  name: string;
}

export interface Team {
  key: TeamKey;
  name: string;
  /** Score carried in when picking up a game midway; 0 for a fresh game. */
  starting_score: number;
  players: [Player, Player];
  /** Starting score plus every round so far. */
  score: number;
}

export type EndRule =
  | { type: "rounds"; rounds: number; target?: null }
  | { type: "target"; target: number; rounds?: null };

export interface RoundSummary {
  number: number;
  score_id: string;
  dealer_id: string;
  went_out_player_id: string | null;
  perfect_cut_player_ids: string[];
  super_samba_round: boolean;
  totals: Record<TeamKey, number>;
  complete: boolean;
}

export interface Game {
  id: string;
  teams: [Team, Team];
  /** Player ids clockwise: A1, B1, A2, B2 (partners sit across). */
  seating: string[];
  first_dealer_id: string;
  end: EndRule;
  rounds: RoundSummary[];
  next_round: number;
  next_dealer_id: string;
  next_initial_meld: number;
  status: "active" | "finished";
  leader: TeamKey | null;
  created_at: string;
}

export interface NewGameRequest {
  teams: [
    { name: string; starting_score: number; player_names: [string, string] },
    { name: string; starting_score: number; player_names: [string, string] },
  ];
  /** Index into the seating order [A1, B1, A2, B2]. */
  first_dealer_index: number;
  end: { type: "rounds"; rounds: number } | { type: "target"; target: number };
}

export interface RoundRequest {
  board_scan_id: string;
  /** Racks of the players still holding cards. */
  hands: { player_id: string; scan_id: string }[];
  went_out_player_id: string | null;
  perfect_cut_player_ids: string[];
  super_samba_round: boolean;
  adjustments: Adjustment[];
}

export type RoundUpdate = Partial<RoundRequest> & { clear_went_out?: boolean };

export interface Round {
  number: number;
  dealer_id: string;
  went_out_player_id: string | null;
  perfect_cut_player_ids: string[];
  hands: { player_id: string; scan_id: string }[];
  score: ScoreBreakdown;
  game: Game;
}
