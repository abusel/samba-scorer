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
