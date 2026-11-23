"""Card domain types. Samba here is played with six standard decks plus jokers,
so a hand can legitimately contain several identical cards."""

from enum import StrEnum

from pydantic import BaseModel, model_validator


class Rank(StrEnum):
    ACE = "A"
    TWO = "2"
    THREE = "3"
    FOUR = "4"
    FIVE = "5"
    SIX = "6"
    SEVEN = "7"
    EIGHT = "8"
    NINE = "9"
    TEN = "10"
    JACK = "J"
    QUEEN = "Q"
    KING = "K"
    JOKER = "JOKER"


class Suit(StrEnum):
    HEARTS = "hearts"
    DIAMONDS = "diamonds"
    CLUBS = "clubs"
    SPADES = "spades"


class Card(BaseModel):
    rank: Rank
    # None for jokers, or when the suit of a non-joker couldn't be read.
    suit: Suit | None = None

    @model_validator(mode="after")
    def _joker_has_no_suit(self) -> "Card":
        if self.rank is Rank.JOKER and self.suit is not None:
            raise ValueError("jokers have no suit")
        return self


# ---- Compact card codes: "10H", "KS", "AD", "2C", "JOKER" ----
# Used in LLM output (a short string is far cheaper to generate and to constrain than an
# object) and as answer values.

SUIT_SYMBOL = {Suit.HEARTS: "♥", Suit.DIAMONDS: "♦", Suit.CLUBS: "♣", Suit.SPADES: "♠"}
_SUIT_CODE = {Suit.HEARTS: "H", Suit.DIAMONDS: "D", Suit.CLUBS: "C", Suit.SPADES: "S"}
_CODE_SUIT = {v: k for k, v in _SUIT_CODE.items()}


def card_label(card: Card) -> str:
    if card.rank is Rank.JOKER:
        return "joker"
    return f"{card.rank.value}{SUIT_SYMBOL[card.suit] if card.suit else ''}"


def card_code(card: Card) -> str:
    if card.rank is Rank.JOKER:
        return "JOKER"
    return f"{card.rank.value}{_SUIT_CODE[card.suit] if card.suit else ''}"


def parse_card_code(code: str, *, allow_unknown_suit: bool = False) -> Card | None:
    """Parse "10H" / "KS" / "JOKER". With allow_unknown_suit, a bare rank ("K") means suit unseen."""
    code = code.strip().upper().replace("♥", "H").replace("♦", "D").replace("♣", "C").replace("♠", "S")
    if code in ("JOKER", "JK", "JO"):
        return Card(rank=Rank.JOKER)
    if allow_unknown_suit:
        try:
            rank = Rank(code)
            return None if rank is Rank.JOKER else Card(rank=rank)
        except ValueError:
            pass
    if len(code) < 2 or code[-1] not in _CODE_SUIT:
        return None
    try:
        rank = Rank(code[:-1])
    except ValueError:
        return None
    return None if rank is Rank.JOKER else Card(rank=rank, suit=_CODE_SUIT[code[-1]])


# ---- Points ----


def card_value(rank: Rank) -> int:
    """Face value: joker 50, 2 and A 20, K-8 10, 7-4 5 (a black 3 in a rack is also 5)."""
    if rank is Rank.JOKER:
        return 50
    if rank in (Rank.TWO, Rank.ACE):
        return 20
    if rank in (Rank.KING, Rank.QUEEN, Rank.JACK, Rank.TEN, Rank.NINE, Rank.EIGHT):
        return 10
    return 5


def score_key(card: Card) -> str:
    """What about a card can change a score: its value, and for a 3 its colour (a red 3
    left in a rack costs 100, a black 3 costs 5). Two cards with the same key score alike."""
    if card.rank is Rank.THREE:
        if card.suit is None:
            return "3-unknown"
        return "3-red" if card.suit in (Suit.HEARTS, Suit.DIAMONDS) else "3-black"
    return str(card_value(card.rank))
