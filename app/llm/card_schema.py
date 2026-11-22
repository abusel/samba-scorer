"""Card shapes shared by the LLM output schemas.

`LlmCard` is what the model fills in (no validators, so the JSON schema stays simple);
`ReadCard` is the validated version we store and return.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.cards import Card, Rank, Suit

Confidence = Literal["high", "low"]


class LlmCard(BaseModel):
    rank: Rank = Field(description="Card rank; JOKER for jokers.")
    suit: Suit | None = Field(description="Card suit; null for jokers or if the suit is not visible.")
    confidence: Confidence = Field(description="'low' if the card is partly hidden or ambiguous.")


class ReadCard(Card):
    confidence: Confidence


def to_read_card(card: LlmCard) -> ReadCard:
    # Models occasionally give a joker a suit; jokers have none.
    suit = None if card.rank is Rank.JOKER else card.suit
    return ReadCard(rank=card.rank, suit=suit, confidence=card.confidence)
