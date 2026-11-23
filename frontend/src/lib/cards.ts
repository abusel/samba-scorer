import type { Card, Rank, Suit } from "../api/types";

export const SUIT_GLYPH: Record<Suit, string> = {
  hearts: "♥︎",
  diamonds: "♦︎",
  clubs: "♣︎",
  spades: "♠︎",
};

export const isRed = (suit: Suit | null) => suit === "hearts" || suit === "diamonds";

/**
 * Samba face values, used only to preview "left in hand" on the photo screen.
 * The authoritative score comes from the backend (app/services/scoring.py).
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

/** Points a rack costs its team: face value, but a red 3 is 100 and a black 3 is 5. */
export function rackValue(cards: Card[]): number {
  return cards.reduce((sum, c) => {
    if (c.rank === "3") return sum + (isRed(c.suit) ? 100 : 5);
    return sum + cardValue(c.rank);
  }, 0);
}

const SUIT_CODE: Record<Suit, string> = { hearts: "H", diamonds: "D", clubs: "C", spades: "S" };
const CODE_SUIT: Record<string, Suit> = { H: "hearts", D: "diamonds", C: "clubs", S: "spades" };

/** "10H", "KS", "JOKER": the card answer format the backend accepts. */
export const cardCode = (c: Card) => (c.rank === "JOKER" ? "JOKER" : `${c.rank}${c.suit ? SUIT_CODE[c.suit] : ""}`);

export function parseCardCode(code: string): Card | null {
  const v = code.trim().toUpperCase();
  if (v === "JOKER") return { rank: "JOKER", suit: null };
  const suit = CODE_SUIT[v.slice(-1)];
  const rank = v.slice(0, -1) as Rank;
  const ranks: Rank[] = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"];
  return suit && ranks.includes(rank) ? { rank, suit } : null;
}

export const cardLabel = (c: Card) => (c.rank === "JOKER" ? "Joker" : `${c.rank}${c.suit ? SUIT_GLYPH[c.suit] : ""}`);
