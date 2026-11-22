import type { Game, Player, Team } from "../api/types";

export const fmt = (n: number) => n.toLocaleString("en-US");
export const signed = (n: number) => (n > 0 ? `+${fmt(n)}` : n < 0 ? `−${fmt(Math.abs(n))}` : "0");

/** Roster order used by pickers: team 1's players, then team 2's. */
export function roster(game: Pick<Game, "teams">): { player: Player; team: Team; teamIndex: 0 | 1 }[] {
  return game.teams.flatMap((team, i) =>
    team.players.map((player) => ({ player, team, teamIndex: i as 0 | 1 })),
  );
}

/** Seating around the table: partners sit across, so teams alternate. */
export function seating(game: Pick<Game, "teams">): Player[] {
  const [a, b] = game.teams;
  return [a.players[0], b.players[0], a.players[1], b.players[1]];
}

export function teamOf(game: Pick<Game, "teams">, playerId: string): { team: Team; teamIndex: 0 | 1 } {
  const i = game.teams.findIndex((t) => t.players.some((p) => p.id === playerId));
  if (i < 0) throw new Error(`player ${playerId} not in game`);
  return { team: game.teams[i]!, teamIndex: i as 0 | 1 };
}

export function partnerOf(game: Pick<Game, "teams">, playerId: string): Player {
  const { team } = teamOf(game, playerId);
  return team.players[0].id === playerId ? team.players[1] : team.players[0];
}

export function playerName(game: Pick<Game, "teams">, playerId: string): string {
  return roster(game).find((r) => r.player.id === playerId)?.player.name ?? "?";
}

export function teamScore(game: Game, teamIndex: 0 | 1): number {
  const team = game.teams[teamIndex];
  return game.hands.reduce((sum, h) => sum + (h.totals[team.id]?.total ?? 0), team.starting_score);
}

export const currentHandNumber = (game: Game) => game.hands.length + 1;

/** Deal passes clockwise (to the left) each hand. */
export function dealerFor(game: Game, handNumber: number): Player {
  const seats = seating(game);
  const first = seats.findIndex((p) => p.id === game.first_dealer_id);
  return seats[(first + handNumber - 1) % seats.length]!;
}

export const initial = (name: string) => (name.trim()[0] ?? "?").toUpperCase();

/** "Jules", "Jules and Sam", "Jules, Sam and Maya" */
export function listNames(names: string[]): string {
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

export const possessive = (name: string) => `${name}'s`;
