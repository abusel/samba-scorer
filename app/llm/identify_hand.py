"""LLM call: read every card on a player's Samba rack from a photo."""

from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from app.cards import Card, Rank, Suit
from app.llm.client import FALLBACK_BETA, LlmCallError, translate_api_error
from app.llm.images import PreparedImage

SYSTEM_PROMPT = """\
You read playing cards from photos for a scorekeeping app for the card game Samba.

Context about the game and the photos:
- The game is played with six standard 52-card decks plus jokers, so a hand can \
contain several copies of the exact same card (for example three 7 of hearts). \
Report every physical card separately, including exact duplicates.
- Each photo is meant to show one player's rack: the holder or tray a player stands \
their hand of cards in. Cards are usually fanned and overlapping, so often only the \
top-left corner index (rank and suit pip) of each card is visible. Read those corner \
indices carefully and count each card once.
- Hands can be large (sometimes dozens of cards after picking up the discard pile), \
so scan the whole rack systematically, left to right, row by row if there is more than one row.
- Suits matter for scoring (for example red threes versus black threes), so read the \
suit color and shape, not just the rank.

What to report:
- Only cards on the rack, facing the camera. Ignore cards on the table, melds, the \
discard pile, the draw pile, and face-down cards.
- outcome "identified": a rack with readable cards is present. List every card. If a \
particular card is partly hidden, blurry or ambiguous, give your best reading and mark \
it confidence "low" rather than leaving it out. Use suit null for a non-joker only \
when the suit is truly not visible. Jokers always have suit null.
- outcome "no_rack": the photo does not show a rack or hand of playing cards (for \
example it shows the table, a person, or something unrelated). Return an empty card list.
- outcome "unreadable": a rack is present but the photo is too blurry, dark, glared, \
cropped or obstructed to read most of the cards. Return an empty card list.
- notes: one or two short sentences for the player. For "no_rack" and "unreadable", \
say what's wrong and how to retake the photo. For "identified", mention anything \
uncertain, or null if everything was clear.
"""

USER_INSTRUCTION = "Identify every card on this player's rack."


class LlmCard(BaseModel):
    rank: Rank = Field(description="Card rank; JOKER for jokers.")
    suit: Suit | None = Field(description="Card suit; null for jokers or if the suit is not visible.")
    confidence: Literal["high", "low"] = Field(description="'low' if the card is partly hidden or ambiguous.")


class IdentifyHandLlmOutput(BaseModel):
    """Schema the model is constrained to via structured outputs."""

    outcome: Literal["identified", "no_rack", "unreadable"]
    cards: list[LlmCard]
    notes: str | None


class IdentifiedCard(Card):
    confidence: Literal["high", "low"]


class IdentifyHandResult(BaseModel):
    outcome: Literal["identified", "no_rack", "unreadable"]
    cards: list[IdentifiedCard]
    notes: str | None
    model: str
    input_tokens: int
    output_tokens: int


async def identify_hand(
    client: anthropic.AsyncAnthropic,
    image: PreparedImage,
    *,
    model: str,
    effort: str,
    max_tokens: int,
) -> IdentifyHandResult:
    try:
        response = await client.beta.messages.parse(
            model=model,
            max_tokens=max_tokens,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            output_config={"effort": effort},
            output_format=IdentifyHandLlmOutput,
            system=SYSTEM_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": image.media_type, "data": image.base64},
                        },
                        {"type": "text", "text": USER_INSTRUCTION},
                    ],
                }
            ],
        )
    except anthropic.APIError as exc:
        raise translate_api_error(exc) from exc

    if response.stop_reason == "refusal":
        raise LlmCallError("image_rejected", "The image could not be processed.")
    if response.stop_reason == "max_tokens":
        raise LlmCallError("llm_bad_output", "The model's answer was cut off before it finished.", retryable=True)

    parsed = response.parsed_output
    if parsed is None:
        raise LlmCallError("llm_bad_output", "The model returned an answer we could not parse.", retryable=True)

    cards = [
        IdentifiedCard(
            rank=c.rank,
            suit=None if c.rank is Rank.JOKER else c.suit,
            confidence=c.confidence,
        )
        for c in parsed.cards
    ]
    if parsed.outcome == "identified" and not cards:
        # A rack with zero readable cards is effectively unreadable.
        return _result(response, "unreadable", [], parsed.notes or "No cards could be read on the rack.")
    if parsed.outcome != "identified":
        cards = []
    return _result(response, parsed.outcome, cards, parsed.notes)


def _result(response, outcome, cards, notes) -> IdentifyHandResult:  # type: ignore[no-untyped-def]
    return IdentifyHandResult(
        outcome=outcome,
        cards=cards,
        notes=notes,
        model=response.model,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
    )
