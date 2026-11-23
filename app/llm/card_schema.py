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


# ---- "Ask a question" capability shared by the hand and board readings ----

CardQuestionKind = Literal["which_card", "how_many"]


class LlmCardFace(BaseModel):
    rank: Rank
    suit: Suit | None = Field(description="null for jokers.")


class LlmCardQuestionFields(BaseModel):
    kind: CardQuestionKind = Field(
        description="which_card: the card can't be read for sure. how_many: identical cards are "
        "stacked so exactly in one spot that they can't be counted."
    )
    card_index: int = Field(description="0-based index, in its card list, of the card this is about.")
    candidates: list[LlmCardFace] = Field(
        description="which_card: 2-4 cards it could be, most likely first. how_many: empty."
    )
    reason: str = Field(description="What's unclear, by position, for the player. No team names.")


class CardQuestion(BaseModel):
    """A question the model asked about one card; answered by the player, applied without the model."""

    kind: CardQuestionKind
    card_index: int
    candidates: list[Card]
    reason: str


def to_card(face: LlmCardFace) -> Card:
    return Card(rank=face.rank, suit=None if face.rank is Rank.JOKER else face.suit)


def to_card_question(q: LlmCardQuestionFields, card_count: int) -> CardQuestion | None:
    """Normalize a model question; None if it points at a card that doesn't exist."""
    if not 0 <= q.card_index < card_count:
        return None
    candidates = [to_card(c) for c in q.candidates] if q.kind == "which_card" else []
    return CardQuestion(kind=q.kind, card_index=q.card_index, candidates=candidates, reason=q.reason)
