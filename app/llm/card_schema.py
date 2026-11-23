"""Card shapes shared by the LLM output schemas.

The model writes cards as short codes ("10H", "KS", "JOKER", or a bare rank like "K" when
the suit can't be seen) and lists the positions of cards it's unsure about. Codes keep the
structured-output grammar small and the output cheap; we parse them into `ReadCard`s here.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.cards import Card, parse_card_code

Confidence = Literal["high", "low"]

CARD_CODES_HELP = (
    'Card codes: rank then suit letter, e.g. "10H", "KS", "AD", "2C", "7D" (H hearts, D diamonds, '
    'C clubs, S spades); "JOKER" for jokers; a bare rank like "K" only if the suit truly can\'t be seen.'
)


class ReadCard(Card):
    confidence: Confidence


def read_cards(codes: list[str], unsure: list[int]) -> tuple[list[ReadCard], dict[int, int]]:
    """Parse card codes, dropping any that don't parse.

    Returns the cards and a map from the model's index to the kept card's index, so
    questions and unsure markers that point at cards still point at the right one.
    """
    unsure_set = set(unsure)
    cards: list[ReadCard] = []
    index_map: dict[int, int] = {}
    for i, code in enumerate(codes):
        card = parse_card_code(code, allow_unknown_suit=True)
        if card is None:
            continue
        index_map[i] = len(cards)
        cards.append(ReadCard(rank=card.rank, suit=card.suit, confidence="low" if i in unsure_set else "high"))
    return cards, index_map


# ---- "Ask a question" capability shared by the hand and board readings ----

CardQuestionKind = Literal["which_card", "how_many"]


class LlmCardQuestionFields(BaseModel):
    kind: CardQuestionKind = Field(
        description="which_card: the card can't be read for sure. how_many: identical cards are "
        "stacked so exactly in one spot that they can't be counted."
    )
    card_index: int = Field(description="0-based index, in its card list, of the card this is about.")
    candidates: list[str] = Field(
        description="which_card: 2-4 card codes it could be, most likely first. how_many: empty."
    )
    reason: str = Field(description="What's unclear, by position, for the player. No team names.")


class CardQuestion(BaseModel):
    """A question the model asked about one card; answered by the player, applied without the model."""

    kind: CardQuestionKind
    card_index: int
    candidates: list[Card]
    reason: str


def to_card_question(q: LlmCardQuestionFields, index_map: dict[int, int]) -> CardQuestion | None:
    """Normalize a model question; None if it points at a card that doesn't exist."""
    if q.card_index not in index_map:
        return None
    candidates: list[Card] = []
    if q.kind == "which_card":
        candidates = [c for c in (parse_card_code(code) for code in q.candidates) if c is not None]
    return CardQuestion(kind=q.kind, card_index=index_map[q.card_index], candidates=candidates, reason=q.reason)
