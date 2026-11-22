import type { Game, Player } from "../../api/types";
import { partnerOf, roster } from "../../lib/game";

/** Players still holding cards, in photo order: partner of whoever went out first, then opponents. */
export function holders(game: Game, wentOut: string): Player[] {
  const partner = partnerOf(game, wentOut);
  const others = roster(game)
    .map((r) => r.player)
    .filter((p) => p.id !== wentOut && p.id !== partner.id);
  return [partner, ...others];
}
