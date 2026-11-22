"""LLM call: read the melds on the table from one or more photos.

One photo often can't capture the whole table (melds run off the frame, hands or
objects cover them), so the model also reports whether its reading is complete and,
if not, exactly what's missing and where to take the next photo. Every call sees
all photos taken so far and merges them into a single reading.
"""

from dataclasses import replace
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from app.cards import Rank, Suit
from app.llm.card_schema import LlmCard, ReadCard, to_read_card
from app.llm.client import LlmOptions, StructuredResult, parse_structured
from app.llm.images import PreparedImage

SYSTEM_PROMPT = """\
You read the melds on the table from photos for a scorekeeping app for the card game Samba.

The game:
- Six standard 52-card decks plus jokers, so identical cards are common. Report every \
physical card separately, including exact duplicates.
- Jokers and 2s are wild cards.
- Four players in two teams of partners; partners sit across from each other. Each \
team lays its melds face up on the table, usually grouped together in one area in \
front of one partner.
- Meld types:
  - "canasta": 3 or more cards of the same rank. Wild cards are allowed in canastas \
(a canasta with wild cards is "dirty", one without is "clean").
  - "samba": 3 or more cards of the same suit in sequence (a straight flush), never \
containing wild cards. A complete samba is 7 cards; a "super samba" runs 4 through \
ace in one suit (11 cards).
  - "wild_canasta": a meld made only of wild cards (jokers and 2s).
  - A 2 sitting in a same-suit sequence where it is the natural next card (for \
example A-2-3 of hearts) is part of a samba; a 2 sitting in a set of another rank is \
a wild card in a canasta.
- Red threes (3 of hearts, 3 of diamonds) are laid face up near a team's melds on \
their own and are not part of any meld.
- Melds are usually fanned or overlapped so you see each card's corner index. A \
finished canasta is sometimes squared into a pile so only the top card shows.

Ignore: the draw pile, the discard pile and its holder, card racks or holders and \
the cards in them, players' hands, face-down cards, score sheets and anything else \
that isn't a meld or a red three on the table.

The photos:
- You may get several photos of the same table taken from different positions or \
angles, numbered in the order they were taken. Merge them into one reading: each \
physical meld must be reported once, even if it appears in several photos. Use the \
clearest view of each meld.
- Describe positions in terms of photo 1's frame (top, bottom, left, right, center) \
plus nearby landmarks such as the discard holder or a rack.

How to report:
- Group melds into "areas": clusters of melds that sit together on the table. Label \
areas "A", "B", "C" and so on. Report what you see; don't force exactly two areas, \
and don't guess which team owns an area.
- For each meld give its kind, its rank (canastas) or suit (sambas), and every \
visible card in it. List samba cards in sequence order. If a card is partly hidden \
or ambiguous, give your best reading with confidence "low" rather than leaving it out.
- Set stacked=true if the meld is squared into a pile so its cards can't all be seen; \
list only the visible card(s).
- Set cut_off=true if part of the meld runs outside every photo's frame or is covered \
in every photo, so some of its cards may be missing from your list.
- Use kind "unclear" when you can't tell what kind of meld it is.

Completeness:
- complete=true only if every meld and red three on the table is fully visible and \
readable across the photos.
- Otherwise complete=false and missing_areas lists each gap as one short instruction \
for the player: what is missing and where to stand or point the camera for the next \
photo (for example: "The melds along the bottom edge are cut off below the 6-10 of \
hearts run. Take a photo from that side of the table.").
- A meld that touches the edge of the frame is a strong sign more of the table is \
out of view; also consider melds that are partly visible at the edges.

Outcome:
- "identified": a Samba table with melds is visible.
- "no_board": the photos don't show a card table with melds (for example a single \
player's rack, or something unrelated). Return no areas.
- "unreadable": melds are present but the photos are too blurry, dark, glared or far \
away to read. Return no areas and say how to retake in notes.
- notes: one or two short sentences for the player, or null.
"""

MeldKind = Literal["canasta", "samba", "wild_canasta", "unclear"]
Outcome = Literal["identified", "no_board", "unreadable"]


class LlmMeld(BaseModel):
    kind: MeldKind
    rank: Rank | None = Field(description="The rank of a canasta; null for other kinds.")
    suit: Suit | None = Field(description="The suit of a samba; null for other kinds.")
    cards: list[LlmCard] = Field(description="Every visible card in the meld; samba cards in sequence order.")
    stacked: bool = Field(description="Squared into a pile so not every card is visible.")
    cut_off: bool = Field(description="Partly outside the frame or covered in every photo.")
    photos: list[int] = Field(description="1-based numbers of the photos this meld appears in.")


class LlmArea(BaseModel):
    label: str = Field(description='"A", "B", "C", ...')
    location: str = Field(description="Where this area is, relative to photo 1's frame and nearby landmarks.")
    melds: list[LlmMeld]
    red_threes: list[LlmCard]


class IdentifyBoardLlmOutput(BaseModel):
    """Schema the model is constrained to via structured outputs."""

    outcome: Outcome
    areas: list[LlmArea]
    complete: bool
    missing_areas: list[str]
    notes: str | None


class Meld(BaseModel):
    kind: MeldKind
    rank: Rank | None
    suit: Suit | None
    cards: list[ReadCard]
    stacked: bool
    cut_off: bool
    photos: list[int]


class MeldArea(BaseModel):
    label: str
    location: str
    melds: list[Meld]
    red_threes: list[ReadCard]


class BoardReading(BaseModel):
    outcome: Outcome
    areas: list[MeldArea]
    complete: bool
    missing_areas: list[str]
    notes: str | None


def build_content(photos: list[PreparedImage]) -> list[dict]:
    content: list[dict] = []
    for i, photo in enumerate(photos, start=1):
        content.append({"type": "text", "text": f"Photo {i}:"})
        content.append(photo.content_block())
    if len(photos) == 1:
        instruction = "Read every meld and red three on the table in this photo."
    else:
        instruction = (
            f"These {len(photos)} photos show the same table. Merge them and read every meld "
            "and red three on the table, reporting each physical meld once."
        )
    content.append({"type": "text", "text": instruction})
    return content


async def identify_board(
    client: anthropic.AsyncAnthropic, photos: list[PreparedImage], opts: LlmOptions
) -> StructuredResult[BoardReading]:
    raw = await parse_structured(
        client,
        opts,
        system=SYSTEM_PROMPT,
        content=build_content(photos),
        output_format=IdentifyBoardLlmOutput,
    )
    return replace(raw, parsed=normalize(raw.parsed, photo_count=len(photos)))  # type: ignore[arg-type]


def normalize(out: IdentifyBoardLlmOutput, *, photo_count: int) -> BoardReading:
    if out.outcome != "identified":
        return BoardReading(outcome=out.outcome, areas=[], complete=False, missing_areas=[], notes=out.notes)

    areas = [
        MeldArea(
            label=a.label,
            location=a.location,
            melds=[_normalize_meld(m, photo_count) for m in a.melds],
            red_threes=[to_read_card(c) for c in a.red_threes],
        )
        for a in out.areas
        if a.melds or a.red_threes
    ]
    if not areas:
        return BoardReading(
            outcome="unreadable",
            areas=[],
            complete=False,
            missing_areas=[],
            notes=out.notes or "No melds could be read on the table.",
        )

    # Don't trust complete=true if the model also flagged gaps.
    any_cut_off = any(m.cut_off for a in areas for m in a.melds)
    complete = out.complete and not out.missing_areas and not any_cut_off
    missing = out.missing_areas
    if not complete and not missing:
        missing = ["Some melds are cut off or covered. Take another photo showing the rest of the table."]
    return BoardReading(outcome="identified", areas=areas, complete=complete, missing_areas=missing, notes=out.notes)


def _normalize_meld(m: LlmMeld, photo_count: int) -> Meld:
    return Meld(
        kind=m.kind,
        rank=m.rank if m.kind == "canasta" else None,
        suit=m.suit if m.kind == "samba" else None,
        cards=[to_read_card(c) for c in m.cards],
        stacked=m.stacked,
        cut_off=m.cut_off,
        photos=sorted({p for p in m.photos if 1 <= p <= photo_count}),
    )
