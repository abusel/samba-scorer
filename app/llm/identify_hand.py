"""LLM call: read every card on a player's Samba rack from a photo."""

from dataclasses import replace
from typing import Literal

import anthropic
from pydantic import BaseModel

from app.llm.card_schema import LlmCard, ReadCard, to_read_card
from app.llm.client import LlmOptions, StructuredResult, parse_structured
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

Outcome = Literal["identified", "no_rack", "unreadable"]


class IdentifyHandLlmOutput(BaseModel):
    """Schema the model is constrained to via structured outputs."""

    outcome: Outcome
    cards: list[LlmCard]
    notes: str | None


class HandReading(BaseModel):
    outcome: Outcome
    cards: list[ReadCard]
    notes: str | None


async def identify_hand(
    client: anthropic.AsyncAnthropic, image: PreparedImage, opts: LlmOptions
) -> StructuredResult[HandReading]:
    raw = await parse_structured(
        client,
        opts,
        system=SYSTEM_PROMPT,
        content=[image.content_block(), {"type": "text", "text": USER_INSTRUCTION}],
        output_format=IdentifyHandLlmOutput,
    )
    return replace(raw, parsed=normalize(raw.parsed))  # type: ignore[arg-type]


def normalize(out: IdentifyHandLlmOutput) -> HandReading:
    if out.outcome != "identified":
        return HandReading(outcome=out.outcome, cards=[], notes=out.notes)
    if not out.cards:
        # A rack with zero readable cards is effectively unreadable.
        return HandReading(outcome="unreadable", cards=[], notes=out.notes or "No cards could be read on the rack.")
    return HandReading(outcome="identified", cards=[to_read_card(c) for c in out.cards], notes=out.notes)
