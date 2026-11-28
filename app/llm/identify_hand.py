"""LLM call: read every card on a player's Samba rack from one or more photos.

Besides the cards, the model can resolve doubt two ways:
- request another photo (part of the rack cut off, blurred, glared, or cards hidden in a
  way a new angle would show), and
- ask the player about one specific card ("which card is this?" / "how many are stacked
  here?"), answered later without another model call.
"""

import asyncio
from dataclasses import replace
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from app.llm.card_schema import (
    CARD_CODES_HELP,
    CardQuestion,
    LlmCardQuestionFields,
    ReadCard,
    read_cards,
    to_card_question,
)
from app.llm.client import LlmOptions, StructuredResult, parse_structured
from app.llm.feedback import Correction, correction_content
from app.llm.images import PreparedImage, rotate_upright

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
- Photos are often taken at an angle, sideways or upside down. Read each card's index in \
whatever orientation it appears; a rotated photo is not a reason to ask for another.
- card_tops_point: for each photo, which way the tops of the cards standing in the rack \
point in the image (a card's top edge points away from the slot it stands in). "up" if \
the photo is upright. If it isn't, the photo will be turned upright and shown to you \
again, so don't worry about reading rotated indexes perfectly.

What to report:
- Only cards standing in the rack, facing the camera. Ignore cards lying on the table \
(melds, scoring piles), the discard pile and its holder, the draw pile, and face-down \
cards.
- Report only cards you can actually see: at least a corner index, or enough of the \
face to identify it. Never add a card you can't see, for example one you suspect is \
hidden behind another. Count the cards you report against the cards you can see before \
answering.
- outcome "identified": a rack with readable cards is present. List every card, left \
to right, as card codes. If a card is partly hidden, blurry or ambiguous, give your best \
reading, put its index in unsure_cards, and ask about it (below) rather than leaving it out.
- {codes}
- outcome "no_rack": the photos do not show a rack or hand of playing cards (for \
example they show the table, a person, or something unrelated). Return an empty card list.
- outcome "unreadable": a rack is present but the photos are too blurry, dark, glared, \
cropped or obstructed to read most of the cards. Return an empty card list.

Resolving doubt. You have two tools; use whichever the player can act on most easily:
- photo_requests: ask for another photo only when a new photo would show something you \
can't read now: part of the rack is outside the frame, a region is blurred or glared, or \
a card's index is completely hidden behind others. Overlapping is normal in a rack: if \
you can read each card's corner index, don't ask for another photo. Each request is one \
short instruction for the player saying what's unclear and how to take \
the next photo (for example: "The right end of the rack is cut off. Take a closer \
photo of the right half of the rack.").
- questions: ask the player about one specific card they can check by looking at their \
rack. "which_card" when you can't tell which card it is (give 2-4 candidates, most \
likely first, as card codes); "how_many" when identical cards are stacked so exactly in \
one spot that you can't count them. card_index is the card's 0-based position in your \
cards list. Every unsure card should have a question or be covered by a photo request.
- Don't ask about cards you can read clearly.
- complete=true if no photo request is needed (questions alone are fine). Otherwise false.
- notes: one or two short sentences for the player, or null. For "no_rack" and \
"unreadable", say what's wrong and how to retake the photo.
""".replace("{codes}", CARD_CODES_HELP)

Outcome = Literal["identified", "no_rack", "unreadable"]
Orientation = Literal["up", "right", "down", "left"]


class IdentifyHandLlmOutput(BaseModel):
    """Schema the model is constrained to via structured outputs."""

    outcome: Outcome
    cards: list[str] = Field(description="Every card on the rack, left to right, as card codes.")
    unsure_cards: list[int] = Field(description="0-based indexes into cards of cards you're not sure about.")
    complete: bool
    photo_requests: list[str] = Field(description="One instruction per gap: what's unclear and how to retake.")
    questions: list[LlmCardQuestionFields]
    card_tops_point: list[Orientation] = Field(
        description="For each photo, in order: which way the tops of the cards standing in the rack point."
    )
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
    client: anthropic.AsyncAnthropic,
    photos: list[PreparedImage],
    opts: LlmOptions,
    correction: Correction | None = None,
) -> StructuredResult[HandReading]:
    raw = await _read(client, photos, opts, correction)
    # Sideways or upside-down photos get misread (a rotated 9 looks like a 6), so if any
    # photo isn't upright, turn it upright and read once more.
    turns = raw.parsed.card_tops_point
    if any(t != "up" for t in turns[: len(photos)]):
        upright = [
            await asyncio.to_thread(rotate_upright, p, turns[i]) if i < len(turns) else p for i, p in enumerate(photos)
        ]
        second = await _read(client, upright, opts, correction)
        raw = replace(
            second,
            input_tokens=raw.input_tokens + second.input_tokens,
            output_tokens=raw.output_tokens + second.output_tokens,
        )
    return replace(raw, parsed=normalize(raw.parsed))  # type: ignore[arg-type]


async def _read(
    client: anthropic.AsyncAnthropic, photos: list[PreparedImage], opts: LlmOptions, correction: Correction | None
) -> StructuredResult[IdentifyHandLlmOutput]:
    return await parse_structured(
        client,
        opts,
        system=SYSTEM_PROMPT,
        content=build_content(photos) + correction_content(correction, "this rack"),
        output_format=IdentifyHandLlmOutput,
    )


def _empty(outcome: Outcome, notes: str | None) -> HandReading:
    return HandReading(outcome=outcome, cards=[], complete=False, photo_requests=[], questions=[], notes=notes)


def normalize(out: IdentifyHandLlmOutput) -> HandReading:
    if out.outcome != "identified":
        return _empty(out.outcome, out.notes)
    if not out.cards:
        # A rack with zero readable cards is effectively unreadable.
        return _empty("unreadable", out.notes or "No cards could be read on the rack.")

    cards, index_map = read_cards(out.cards, out.unsure_cards)
    if not cards:
        return _empty("unreadable", out.notes or "No cards could be read on the rack.")
    questions = [q for q in (to_card_question(q, index_map) for q in out.questions) if q is not None]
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
