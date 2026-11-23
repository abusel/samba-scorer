import type { Game, Player, Team } from "../api/types";

export const fmt = (n: number) => n.toLocaleString("en-US");
export const signed = (n: number) => (n > 0 ? `+${fmt(n)}` : n < 0 ? `−${fmt(Math.abs(n))}` : "0");

/** Roster order used by pickers: team A's players, then team B's. */
export function roster(game: Pick<Game, "teams">): { player: Player; team: Team; teamIndex: 0 | 1 }[] {
  return game.teams.flatMap((team, i) => team.players.map((player) => ({ player, team, teamIndex: i as 0 | 1 })));
}

/** Seating around the table, clockwise: partners sit across, so teams alternate. */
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

export function playerName(game: Pick<Game, "teams">, playerId: string | null | undefined): string {
  return roster(game).find((r) => r.player.id === playerId)?.player.name ?? "?";
}

export function playerById(game: Pick<Game, "teams">, playerId: string): Player {
  const found = roster(game).find((r) => r.player.id === playerId);
  if (!found) throw new Error(`player ${playerId} not in game`);
  return found.player;
}

/** "Round 2 of 4" or "Round 2 · first to 10,000". */
export function roundLabel(game: Game, n: number): string {
  return game.end.type === "rounds" ? `Round ${n} of ${game.end.rounds}` : `Round ${n} · first to ${fmt(game.end.target)}`;
}

/** How the game ends, for headings. */
export function endLabel(game: Game): string {
  return game.end.type === "rounds"
    ? `${game.end.rounds} ${game.end.rounds === 1 ? "round" : "rounds"}`
    : `First to ${fmt(game.end.target)}`;
}

export const initial = (name: string) => (name.trim()[0] ?? "?").toUpperCase();

/** "Jules", "Jules and Sam", "Jules, Sam and Maya" */
export function listNames(names: string[]): string {
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

export const possessive = (name: string) => `${name}'s`;

/**
 * The super-samba choice is made before a round is played and needed again when it's
 * scored, possibly after the phone has reloaded the page, so it lives in localStorage.
 */
export const superSambaChoice = {
  key: (gameId: string, round: number) => `samba.super.${gameId}.${round}`,
  get(gameId: string, round: number): boolean {
    try {
      return localStorage.getItem(this.key(gameId, round)) === "1";
    } catch {
      return false;
    }
  },
  set(gameId: string, round: number, on: boolean) {
    try {
      if (on) localStorage.setItem(this.key(gameId, round), "1");
      else localStorage.removeItem(this.key(gameId, round));
    } catch {
      /* private mode: the choice lasts only for this page load */
    }
  },
};
