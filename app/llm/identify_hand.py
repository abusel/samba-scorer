"""LLM call: read every card on a player's Samba rack from one or more photos.

Besides the cards, the model can resolve doubt two ways:
- request another photo (part of the rack cut off, blurred, glared, or cards hidden in a
  way a new angle would show), and
- ask the player about one specific card ("which card is this?" / "how many are stacked
  here?"), answered later without another model call.
"""

from dataclasses import replace
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from app.llm.card_schema import (
    CardQuestion,
    LlmCard,
    LlmCardQuestionFields,
    ReadCard,
    to_card_question,
    to_read_card,
)
from app.llm.client import LlmOptions, StructuredResult, parse_structured
from app.llm.images import PreparedImage

SYSTEM_PROMPT = """\
You read playing cards from photos for a scorekeeping app for the card game Samba.

Context about the game and the photos:
- The game is played with six standard 52-card decks plus jokers, so a hand can \
contain several copies of the exact same card (for example three 7 of hearts). \
Report every physical card separately, including exact duplicates.
- The photos show one player's rack: the holder or tray a player stands their hand of \
cards in. Cards are usually fanned and overlapping, so often only the top-left corner \
index (rank and suit pip) of each card is visible. Read those corner indices carefully \
and count each card once.
- Hands can be large (sometimes dozens of cards after picking up the discard pile), \
so scan the whole rack systematically, left to right, row by row if there is more than one row.
- Suits matter for scoring (for example red threes versus black threes), so read the \
suit color and shape, not just the rank.
- You may get several photos of the same rack (for example a close-up of one end). \
Merge them into one list, counting each physical card once.

What to report:
- Only cards on the rack, facing the camera. Ignore cards on the table, melds, the \
discard pile, the draw pile, and face-down cards.
- outcome "identified": a rack with readable cards is present. List every card, left \
to right. If a card is partly hidden, blurry or ambiguous, give your best reading, mark \
it confidence "low", and ask about it (below) rather than leaving it out. Use suit null \
for a non-joker only when the suit is truly not visible. Jokers always have suit null.
- outcome "no_rack": the photos do not show a rack or hand of playing cards (for \
example they show the table, a person, or something unrelated). Return an empty card list.
- outcome "unreadable": a rack is present but the photos are too blurry, dark, glared, \
cropped or obstructed to read most of the cards. Return an empty card list.

Resolving doubt. You have two tools; use whichever the player can act on most easily:
- photo_requests: ask for another photo when a new photo would show what you can't see: \
part of the rack is outside the frame, a region is blurred or glared, or cards are \
hidden behind others in a way a different angle or a close-up would reveal. Each \
request is one short instruction for the player saying what's unclear and how to take \
the next photo (for example: "The right end of the rack is cut off. Take a closer \
photo of the right half of the rack.").
- questions: ask the player about one specific card they can check by looking at their \
rack. "which_card" when you can't tell which card it is (give 2-4 candidates, most \
likely first); "how_many" when identical cards are stacked so exactly in one spot that \
you can't count them. card_index is the card's 0-based position in your cards list. \
Every low-confidence card should have a question or be covered by a photo request.
- Don't ask about cards you can read clearly.
- complete=true if no photo request is needed (questions alone are fine). Otherwise false.
- notes: one or two short sentences for the player, or null. For "no_rack" and \
"unreadable", say what's wrong and how to retake the photo.
"""

Outcome = Literal["identified", "no_rack", "unreadable"]


class IdentifyHandLlmOutput(BaseModel):
    """Schema the model is constrained to via structured outputs."""

    outcome: Outcome
    cards: list[LlmCard]
    complete: bool
    photo_requests: list[str] = Field(description="One instruction per gap: what's unclear and how to retake.")
    questions: list[LlmCardQuestionFields]
    notes: str | None


class HandReading(BaseModel):
    outcome: Outcome
    cards: list[ReadCard]
    complete: bool
    photo_requests: list[str]
    questions: list[CardQuestion]
    notes: str | None


def build_content(photos: list[PreparedImage]) -> list[dict]:
    content: list[dict] = []
    for i, photo in enumerate(photos, start=1):
        if len(photos) > 1:
            content.append({"type": "text", "text": f"Photo {i}:"})
        content.append(photo.content_block())
    if len(photos) == 1:
        instruction = "Identify every card on this player's rack."
    else:
        instruction = (
            f"These {len(photos)} photos show the same player's rack. Merge them and identify every "
            "card, counting each physical card once."
        )
    content.append({"type": "text", "text": instruction})
    return content


async def identify_hand(
    client: anthropic.AsyncAnthropic, photos: list[PreparedImage], opts: LlmOptions
) -> StructuredResult[HandReading]:
    raw = await parse_structured(
        client,
        opts,
        system=SYSTEM_PROMPT,
        content=build_content(photos),
        output_format=IdentifyHandLlmOutput,
    )
    return replace(raw, parsed=normalize(raw.parsed))  # type: ignore[arg-type]


def _empty(outcome: Outcome, notes: str | None) -> HandReading:
    return HandReading(outcome=outcome, cards=[], complete=False, photo_requests=[], questions=[], notes=notes)


def normalize(out: IdentifyHandLlmOutput) -> HandReading:
    if out.outcome != "identified":
        return _empty(out.outcome, out.notes)
    if not out.cards:
        # A rack with zero readable cards is effectively unreadable.
        return _empty("unreadable", out.notes or "No cards could be read on the rack.")

    cards = [to_read_card(c) for c in out.cards]
    questions = [q for q in (to_card_question(q, len(cards)) for q in out.questions) if q is not None]
    requests = [r.strip() for r in out.photo_requests if r.strip()]
    complete = out.complete and not requests
    if not complete and not requests:
        requests = ["Some cards are hidden or unclear. Take a closer photo of the rack."]
    return HandReading(
        outcome="identified",
        cards=cards,
        complete=complete,
        photo_requests=[] if complete else requests,
        questions=questions,
        notes=out.notes,
    )
