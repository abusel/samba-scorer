import type { IdentifiedCard, Rank, Suit } from "../api/types";

export const SUIT_GLYPH: Record<Suit, string> = {
  hearts: "♥︎",
  diamonds: "♦︎",
  clubs: "♣︎",
  spades: "♠︎",
};

export const isRed = (suit: Suit | null) => suit === "hearts" || suit === "diamonds";

/**
 * Samba point values, used only to preview "left in hand" on the photo screen.
 * The authoritative hand score will come from the backend.
 */
export function cardValue(rank: Rank): number {
  switch (rank) {
    case "JOKER":
      return 50;
    case "A":
    case "2":
      return 20;
    case "K":
    case "Q":
    case "J":
    case "10":
    case "9":
    case "8":
      return 10;
    default:
      return 5;
  }
}

export const handValue = (cards: IdentifiedCard[]) => cards.reduce((sum, c) => sum + cardValue(c.rank), 0);
