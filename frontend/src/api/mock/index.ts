/**
 * In-memory stand-in for the backend. Every function matches the signature the
 * real endpoint module (../endpoints.ts) exposes, so swapping is one flag.
 */
import { cardValue } from "../../lib/cards";
import { teamOf } from "../../lib/game";
import { ApiError, tokenStore } from "../client";
import type {
  FollowUpQuestion,
  Game,
  HandResult,
  IdentifiedCard,
  IdentifyHandResponse,
  NewGameRequest,
  Rank,
  SubmitHandRequest,
  Suit,
  TablePhotoAnalysis,
  TableShotKind,
  TeamTotals,
  TokenResponse,
  User,
} from "../types";
import { db, delay, rng, save, uid } from "./db";

// ---- auth -----------------------------------------------------------------

function issue(email: string): TokenResponse {
  return { access_token: `mock.${email}`, token_type: "bearer", expires_in: 60 * 60 * 24 * 7 };
}

export async function register(email: string, password: string): Promise<TokenResponse> {
  await delay();
  email = email.trim().toLowerCase();
  if (password.length < 8) throw new ApiError(422, "validation_error", "Passwords need at least 8 characters.");
  if (db().users[email]) throw new ApiError(409, "email_taken", "An account with that email already exists.");
  db().users[email] = { id: uid(), email, is_admin: false, credit_balance: 20, created_at: new Date().toISOString() };
  save();
  return issue(email);
}

export async function login(email: string, password: string): Promise<TokenResponse> {
  await delay();
  email = email.trim().toLowerCase();
  if (!db().users[email] || password.length < 8) {
    throw new ApiError(401, "invalid_credentials", "Incorrect email or password.");
  }
  return issue(email);
}

export async function me(): Promise<User> {
  await delay(150);
  const email = tokenStore.get()?.replace(/^mock\./, "");
  const user = email ? db().users[email] : undefined;
  if (!user) throw new ApiError(401, "not_authenticated", "Sign in to continue.");
  return user;
}

// ---- games ----------------------------------------------------------------

function findGame(id: string): Game {
  const game = db().games.find((g) => g.id === id);
  if (!game) throw new ApiError(404, "game_not_found", "That game doesn't exist.");
  return game;
}

export async function listGames(): Promise<Game[]> {
  await delay(150);
  return [...db().games].sort((a, b) => b.created_at.localeCompare(a.created_at));
}

export async function getGame(id: string): Promise<Game> {
  await delay(150);
  return structuredClone(findGame(id));
}

export async function createGame(body: NewGameRequest): Promise<Game> {
  await delay();
  const teams = body.teams.map((t) => ({
    id: uid(),
    name: t.name,
    starting_score: t.starting_score,
    players: t.player_names.map((name) => ({ id: uid(), name })),
  })) as Game["teams"];
  const rosterOrder = [teams[0].players[0], teams[0].players[1], teams[1].players[0], teams[1].players[1]];
  const game: Game = {
    id: uid(),
    target_score: 10_000,
    teams,
    first_dealer_id: rosterOrder[body.first_dealer_index]!.id,
    hands: [],
    status: "active",
    created_at: new Date().toISOString(),
  };
  db().games.push(game);
  save();
  return structuredClone(game);
}

// ---- photos -----------------------------------------------------------------

// Keep each identify result so submitHand can score "left in hand" from it.
const handJobs = new Map<string, IdentifiedCard[]>();

const RANKS: Rank[] = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "JOKER"];
const SUITS: Suit[] = ["hearts", "diamonds", "clubs", "spades"];

/** Matches POST /hands/identify, including the 422 outcome errors. */
export async function identifyHand(image: File): Promise<IdentifyHandResponse> {
  await delay(1400);
  if (/blurry|unreadable/i.test(image.name)) {
    throw new ApiError(422, "hand_unreadable", "The photo is too blurry to read. Hold steady and retake it.");
  }
  if (/table|norack/i.test(image.name)) {
    throw new ApiError(422, "no_rack_detected", "We couldn't find a card rack. Photograph just this player's cards.");
  }
  const rand = rng(image.size + image.lastModified);
  const count = 2 + Math.floor(rand() * 8);
  const cards: IdentifiedCard[] = Array.from({ length: count }, () => {
    const rank = RANKS[Math.floor(rand() * RANKS.length)]!;
    return {
      rank,
      suit: rank === "JOKER" ? null : SUITS[Math.floor(rand() * 4)]!,
      confidence: rand() < 0.1 ? "low" : "high",
    };
  });
  const user = await me().catch(() => null);
  const job_id = uid();
  handJobs.set(job_id, cards);
  return {
    job_id,
    cards,
    card_count: cards.length,
    low_confidence_count: cards.filter((c) => c.confidence === "low").length,
    notes: null,
    credits_charged: 1,
    credit_balance: user?.credit_balance ?? 0,
  };
}

export async function analyzeTablePhoto(
  image: File,
  kind: TableShotKind,
  playerId: string | null,
): Promise<TablePhotoAnalysis> {
  await delay(1100);
  const melds = 6 + ((image.size >> 4) % 8);
  return { id: uid(), kind, player_id: playerId, summary: kind === "board" ? `${melds} melds found` : "captured" };
}

// ---- hand ----------------------------------------------------------------

/** What the table photos couldn't settle. Always the same two for now. */
export async function getQuestions(gameId: string, wentOutPlayerId: string): Promise<FollowUpQuestion[]> {
  await delay(600);
  const game = findGame(gameId);
  const { team: outTeam } = teamOf(game, wentOutPlayerId);
  const other = game.teams.find((t) => t.id !== outTeam.id)!;
  return [
    {
      id: "wild-pile-jokers",
      kind: "count",
      team_id: outTeam.id,
      context: `Team ${outTeam.name} · wild pile`,
      prompt: "How many jokers were in your wild pile?",
      min: 0,
      max: 7,
      default: 2,
      unit: ["joker", "jokers"],
      note: "We counted 7 wild cards in the pile, so {rest} {rest:is a 2|are 2s}.",
    },
    {
      id: "eights-canasta-mixed",
      kind: "choice",
      team_id: other.id,
      context: `Team ${other.name} · canasta of 8s`,
      prompt: "Any wild cards under the top 8?",
      options: [
        { value: "natural", label: "No, all natural" },
        { value: "mixed", label: "Yes, mixed" },
      ],
      default: "mixed",
      note: "Natural canastas score 500. Mixed canastas score 300.",
    },
  ];
}

/** Fake scoring: plausible numbers that react to the inputs. Real math lives server-side. */
export async function submitHand(gameId: string, body: SubmitHandRequest, replaceNumber?: number): Promise<HandResult> {
  await delay(900);
  const game = findGame(gameId);
  const outTeamId = teamOf(game, body.went_out_player_id).team.id;
  const jokers = Number(body.answers["wild-pile-jokers"] ?? 0);
  const mixed = body.answers["eights-canasta-mixed"] === "mixed";

  const totals: Record<string, TeamTotals> = {};
  for (const team of game.teams) {
    const out = team.id === outTeamId;
    const leftInHand = -team.players.reduce((sum, p) => {
      const cards = handJobs.get(body.hand_job_ids[p.id] ?? "") ?? [];
      return sum + cards.reduce((s, c) => s + cardValue(c.rank), 0);
    }, 0);
    const t: TeamTotals = {
      sambas: out ? 1500 : 0,
      canastas: out ? 800 : 300 + (mixed ? 300 : 500),
      melded_cards: out ? 725 + jokers * 30 : 610,
      going_out: out ? 200 : 0,
      perfect_30: body.perfect_30_player_ids.filter((id) => team.players.some((p) => p.id === id)).length * 100,
      left_in_hand: leftInHand,
      total: 0,
    };
    t.total = t.sambas + t.canastas + t.melded_cards + t.going_out + t.perfect_30 + t.left_in_hand;
    totals[team.id] = t;
  }

  const number = replaceNumber ?? game.hands.length + 1;
  const seats = [game.teams[0].players[0], game.teams[1].players[0], game.teams[0].players[1], game.teams[1].players[1]];
  const firstSeat = seats.findIndex((p) => p.id === game.first_dealer_id);
  const hand: HandResult = {
    id: uid(),
    number,
    dealer_id: seats[(firstSeat + number - 1) % 4]!.id,
    went_out_player_id: body.went_out_player_id,
    went_out_with_samba: true,
    perfect_30_player_ids: body.perfect_30_player_ids,
    totals,
    created_at: new Date().toISOString(),
  };
  if (replaceNumber) game.hands[replaceNumber - 1] = hand;
  else game.hands.push(hand);

  const scores = game.teams.map((t) => game.hands.reduce((s, h) => s + (h.totals[t.id]?.total ?? 0), t.starting_score));
  game.status = scores.some((s) => s >= game.target_score) ? "finished" : "active";
  save();
  return structuredClone(hand);
}

