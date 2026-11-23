"""LLM call: read each team's open melds and scoring piles from one or more table photos.

Every photo is tagged with the team whose seat it was taken from. Partners sit across from
each other, so the photographer's team is on the near/far sides of that photo and the other
team is to the left/right; the model uses that to assign everything it sees to a team.

One photo often can't capture the whole table, so the model also says whether its reading
is complete and, if not, what's missing and from which team's side to take the next photo.
Every call sees all photos taken so far and merges them into a single reading.
"""

from collections import Counter
from dataclasses import replace
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from app.cards import Rank, Suit, parse_card_code
from app.llm.card_schema import (
    CARD_CODES_HELP,
    CardQuestion,
    LlmCardQuestionFields,
    ReadCard,
    read_cards,
    to_card_question,
)
from app.llm.client import LlmOptions, StructuredResult, parse_structured
from app.llm.images import PreparedImage

TeamKey = Literal["A", "B"]

SYSTEM_PROMPT = """\
You read the cards on the table from photos for a scorekeeping app for the card game Samba.

The game:
- Six standard 52-card decks plus jokers, so identical cards are common. Report every \
physical card separately, including exact duplicates.
- Jokers and 2s are wild cards.
- Four players in two teams, Team A and Team B. Partners sit across from each other.
- Meld types:
  - "canasta": 3 or more cards of the same rank. Wild cards are allowed (a canasta with \
wild cards is "dirty", one without is "clean").
  - "samba": 3 or more cards of the same suit in sequence (a straight flush), never \
containing wild cards.
  - "wild_canasta": a meld made only of wild cards (jokers and 2s).
  - A 2 that is the natural next card in a same-suit sequence (for example A-2-3 of \
hearts) is part of a samba; a 2 in a set of another rank is a wild card in a canasta.
- Red threes (3 of hearts, 3 of diamonds) are not melded. Each team keeps its red threes \
in their own squared pile, with a red three on top, separate from the scoring piles. A \
red-three pile can hold any number of cards; it is never one of the 7-card scoring piles.

How each team lays out its cards:
- Open melds area: melds still being built, spread out so each card's corner index \
shows. Canastas are on one side (each canasta is a column or fanned line of matching \
ranks); sambas are on the other side (suited runs).
- Scoring area: completed melds squared into piles, so only each pile's top card is \
visible. The piles are organized into groups:
  - 1000-point piles: completed sambas ("samba"), canastas of seven 7s ("sevens"), and \
canastas of seven wild cards ("wild").
  - 500-point piles: clean canastas, seven natural cards of one rank ("clean").
  - Dirty piles: canastas containing one or more wild cards ("dirty").
  Classify each pile from the group it sits in and its top card. Use "unknown" if you \
can't tell.

Which team is which:
- Each photo says which team's seat it was taken from. In that photo, that team's \
players sit nearest the camera and directly across (far side); the other team's players \
sit to the camera's left and right. Cards sitting in front of a player belong to that \
player's team.
- Give every open meld, scoring pile and red-three pile an owner: "A" or "B". If a cluster \
of cards can't be attributed confidently (for example it sits in a corner between two \
seats), list the cluster in unassigned_clusters with an id ("U0", "U1", ...) and a \
description of where it is, and use that id as the owner instead of guessing.

Ignore: the draw pile, the discard pile and its holder, card racks or holders and the \
cards in them, players' hands, score sheets and anything else that isn't a meld, a \
scoring pile or a red-three pile.

Multiple photos:
- You may get several photos of the same table from different seats or angles, numbered \
in the order taken. Merge them into one reading: report each physical meld or pile once, \
even if it appears in several photos, using the clearest view.

Reading cards:
- {codes}
- For each open meld give its owner, its kind, and every visible card. List samba cards \
in sequence order. If a card is partly hidden or ambiguous, give your best reading and \
put its index in unsure_cards rather than leaving it out.
- For each scoring pile give its owner, its category and its top card.
- Set cut_off=true on a meld or pile that runs outside every photo's frame or is covered \
in every photo, so it may be missing cards or its top card can't be read.
- List each team's red-three pile if you see one. You can't count the cards in it; the \
player will be asked.

Questions about open-meld cards:
- When the player could settle something by looking at the table, ask instead of \
guessing: "which_card" when you can't tell which card one meld card is (give 2-4 \
candidates as card codes, most likely first); "how_many" when identical cards in a \
meld are stacked so exactly you can't count them. Identify the card by the meld's \
0-based index in melds and the card's 0-based index in that meld's cards. Every unsure \
meld card should have a question or be covered by a photo request. Don't ask about \
cards you can read clearly, and prefer a photo request when a new photo would show it.

Completeness and photo requests:
- complete=true only if every open meld, scoring pile and red-three pile of both teams \
is fully visible and readable across the photos. A team simply having no red-three pile \
is fine; don't request a photo just to look for one.
- Otherwise complete=false, and photo_requests lists each gap: whose cards (team, or \
null if unknown), which zone, which team's side of the table the next photo should be \
taken from to see it best (or null if anywhere works), and a short reason describing \
what is missing by its position (for example: "The piles along the bottom edge of photo \
1 are cut off."). Don't write team names in the reason.
- Cards touching the edge of the frame are a strong sign more of the table is out of view.

Outcome:
- "identified": a Samba table with melds or scoring piles is visible.
- "no_board": the photos don't show a card table with melds (for example a single \
player's rack, or something unrelated). Leave everything empty.
- "unreadable": melds are present but the photos are too blurry, dark, glared or far \
away to read. Leave everything empty and say how to retake in notes.
- notes: one or two short sentences for the player, or null.
""".replace("{codes}", CARD_CODES_HELP)

MeldKind = Literal["canasta", "samba", "wild_canasta", "unclear"]
PileCategory = Literal["samba", "sevens", "wild", "clean", "dirty", "unknown"]
Zone = Literal["open_melds", "scoring_piles", "red_threes", "table"]
Outcome = Literal["identified", "no_board", "unreadable"]


# ---- Schema the model fills in (structured outputs) ----
# Kept deliberately flat, with cards as short string codes: structured outputs compile the
# schema into a grammar, and nesting card objects inside per-team containers made that
# grammar too large for the API to accept.

_OWNER = Field(description='"A", "B", or the id of an unassigned cluster ("U0", "U1", ...).')
_CUT_OFF = Field(description="Partly outside the frame or covered in every photo.")
_PHOTOS = Field(description="1-based numbers of the photos this appears in.")


class LlmMeld(BaseModel):
    owner: str = _OWNER
    kind: MeldKind
    cards: list[str] = Field(description="Every visible card as card codes; samba cards in sequence order.")
    unsure_cards: list[int] = Field(description="0-based indexes into cards of cards you're not sure about.")
    cut_off: bool = _CUT_OFF
    photos: list[int] = _PHOTOS


class LlmPile(BaseModel):
    owner: str = _OWNER
    category: PileCategory
    top_card: str | None = Field(description="Card code of the visible top card; null if it can't be read.")
    cut_off: bool = _CUT_OFF
    photos: list[int] = _PHOTOS


class LlmRedThreePile(BaseModel):
    owner: str = _OWNER
    cut_off: bool = _CUT_OFF
    photos: list[int] = _PHOTOS


class LlmCluster(BaseModel):
    id: str = Field(description='"U0", "U1", ...')
    location: str = Field(description="Where this cluster is, relative to photo 1's frame and nearby landmarks.")


class LlmPhotoRequest(BaseModel):
    team: TeamKey | None = Field(description="Whose cards are missing; null if unknown.")
    zone: Zone
    shoot_from_team: TeamKey | None = Field(
        description="Which team's side of the table to take the next photo from; null if anywhere works."
    )
    reason: str = Field(description="What is missing, by position. No team names.")


class LlmMeldCardQuestion(LlmCardQuestionFields):
    meld_index: int = Field(description="0-based index of the meld in melds.")


class IdentifyBoardLlmOutput(BaseModel):
    outcome: Outcome
    melds: list[LlmMeld]
    piles: list[LlmPile]
    red_three_piles: list[LlmRedThreePile]
    unassigned_clusters: list[LlmCluster]
    complete: bool
    photo_requests: list[LlmPhotoRequest]
    questions: list[LlmMeldCardQuestion]
    notes: str | None


# ---- Validated reading we store and return ----


class Meld(BaseModel):
    kind: MeldKind
    rank: Rank | None
    suit: Suit | None
    cards: list[ReadCard]
    cut_off: bool
    photos: list[int]


class Pile(BaseModel):
    category: PileCategory
    top_card: ReadCard | None
    cut_off: bool
    photos: list[int]


class RedThreePile(BaseModel):
    """Seen on the table; how many red threes it holds is asked, not read."""

    cut_off: bool
    photos: list[int]


class TeamCards(BaseModel):
    open_melds: list[Meld] = []
    scoring_piles: list[Pile] = []
    red_three_pile: RedThreePile | None = None

    def is_empty(self) -> bool:
        return not (self.open_melds or self.scoring_piles or self.red_three_pile)

    def has_cut_off(self) -> bool:
        return (
            any(m.cut_off for m in self.open_melds)
            or any(p.cut_off for p in self.scoring_piles)
            or bool(self.red_three_pile and self.red_three_pile.cut_off)
        )


class UnassignedCards(TeamCards):
    location: str


class PhotoRequest(BaseModel):
    team: TeamKey | None
    zone: Zone
    shoot_from_team: TeamKey | None
    reason: str


class MeldCardQuestion(CardQuestion):
    owner: str  # "A", "B" or "U<n>"
    meld_index: int


class BoardReading(BaseModel):
    outcome: Outcome
    team_a: TeamCards
    team_b: TeamCards
    unassigned: list[UnassignedCards]
    complete: bool
    photo_requests: list[PhotoRequest]
    questions: list[MeldCardQuestion] = []
    notes: str | None

    def owner_cards(self, owner: str) -> TeamCards | None:
        if owner == "A":
            return self.team_a
        if owner == "B":
            return self.team_b
        if owner.startswith("U") and owner[1:].isdigit() and int(owner[1:]) < len(self.unassigned):
            return self.unassigned[int(owner[1:])]
        return None


def build_content(photos: list[tuple[PreparedImage, TeamKey]]) -> list[dict]:
    content: list[dict] = []
    for i, (photo, team) in enumerate(photos, start=1):
        other = "B" if team == "A" else "A"
        content.append(
            {
                "type": "text",
                "text": f"Photo {i}, taken from a Team {team} seat (Team {team} is near and far, "
                f"Team {other} is left and right):",
            }
        )
        content.append(photo.content_block())
    if len(photos) == 1:
        instruction = "Read every open meld, scoring pile and red-three pile on the table in this photo."
    else:
        instruction = (
            f"These {len(photos)} photos show the same table. Merge them and read every open meld, "
            "scoring pile and red-three pile, reporting each one once."
        )
    content.append({"type": "text", "text": instruction})
    return content


async def identify_board(
    client: anthropic.AsyncAnthropic, photos: list[tuple[PreparedImage, TeamKey]], opts: LlmOptions
) -> StructuredResult[BoardReading]:
    raw = await parse_structured(
        client,
        opts,
        system=SYSTEM_PROMPT,
        content=build_content(photos),
        output_format=IdentifyBoardLlmOutput,
    )
    return replace(raw, parsed=normalize(raw.parsed, photo_count=len(photos)))  # type: ignore[arg-type]


def _empty(outcome: Outcome, notes: str | None) -> BoardReading:
    return BoardReading(
        outcome=outcome,
        team_a=TeamCards(),
        team_b=TeamCards(),
        unassigned=[],
        complete=False,
        photo_requests=[],
        questions=[],
        notes=notes,
    )


def normalize(out: IdentifyBoardLlmOutput, *, photo_count: int) -> BoardReading:
    if out.outcome != "identified":
        return _empty(out.outcome, out.notes)

    # Unassigned clusters, in the order declared; owners we can't place go to a catch-all.
    cluster_ids: list[str] = []
    locations: dict[str, str] = {}
    for c in out.unassigned_clusters:
        cid = _owner_key(c.id)
        if cid not in ("A", "B") and cid not in locations:
            cluster_ids.append(cid)
            locations[cid] = c.location

    def owner_of(raw: str) -> str:
        key = _owner_key(raw)
        if key in ("A", "B") or key in locations:
            return key
        if "?" not in locations:
            cluster_ids.append("?")
            locations["?"] = "Not specified"
        return "?"

    groups: dict[str, TeamCards] = {}

    def group(owner: str) -> TeamCards:
        return groups.setdefault(owner, TeamCards())

    # model meld index -> (owner, index within owner, card index map)
    meld_refs: dict[int, tuple[str, int, dict[int, int]]] = {}
    for i, m in enumerate(out.melds):
        cards, index_map = read_cards(m.cards, m.unsure_cards)
        if not cards:
            continue
        owner = owner_of(m.owner)
        melds = group(owner).open_melds
        meld_refs[i] = (owner, len(melds), index_map)
        melds.append(
            Meld(
                kind=m.kind,
                rank=_canasta_rank(cards) if m.kind == "canasta" else None,
                suit=_samba_suit(cards) if m.kind == "samba" else None,
                cards=cards,
                cut_off=m.cut_off,
                photos=_photos(m.photos, photo_count),
            )
        )
    for p in out.piles:
        top = parse_card_code(p.top_card, allow_unknown_suit=True) if p.top_card else None
        group(owner_of(p.owner)).scoring_piles.append(
            Pile(
                category=p.category,
                top_card=ReadCard(rank=top.rank, suit=top.suit, confidence="high") if top else None,
                cut_off=p.cut_off,
                photos=_photos(p.photos, photo_count),
            )
        )
    for r in out.red_three_piles:
        g = group(owner_of(r.owner))
        if g.red_three_pile is None:  # one per owner
            g.red_three_pile = RedThreePile(cut_off=r.cut_off, photos=_photos(r.photos, photo_count))

    team_a, team_b = group("A"), group("B")
    # Drop empty clusters and renumber the rest U0, U1, ... so ids match list positions.
    unassigned: list[UnassignedCards] = []
    owner_map = {"A": "A", "B": "B"}
    for cid in cluster_ids:
        g = groups.get(cid)
        if g is not None and not g.is_empty():
            owner_map[cid] = f"U{len(unassigned)}"
            unassigned.append(UnassignedCards(location=locations[cid], **g.model_dump()))
    if team_a.is_empty() and team_b.is_empty() and not unassigned:
        return _empty("unreadable", out.notes or "No melds or scoring piles could be read on the table.")

    requests = [PhotoRequest(**r.model_dump()) for r in out.photo_requests]
    # Don't trust complete=true if anything is flagged as cut off.
    any_cut_off = team_a.has_cut_off() or team_b.has_cut_off() or any(u.has_cut_off() for u in unassigned)
    complete = out.complete and not requests and not any_cut_off
    if not complete and not requests:
        requests = [
            PhotoRequest(team=None, zone="table", shoot_from_team=None, reason="Some cards are cut off or covered.")
        ]

    questions: list[MeldCardQuestion] = []
    for q in out.questions:
        ref = meld_refs.get(q.meld_index)
        if ref is None:
            continue
        owner, local_index, index_map = ref
        card_q = to_card_question(q, index_map)
        if card_q:
            questions.append(MeldCardQuestion(**card_q.model_dump(), owner=owner_map[owner], meld_index=local_index))

    return BoardReading(
        outcome="identified",
        team_a=team_a,
        team_b=team_b,
        unassigned=unassigned,
        complete=complete,
        photo_requests=requests if not complete else [],
        questions=questions,
        notes=out.notes,
    )


def _owner_key(raw: str) -> str:
    key = raw.strip().upper()
    return key.removeprefix("TEAM").strip() if key.startswith("TEAM") else key


def _canasta_rank(cards: list[ReadCard]) -> Rank | None:
    naturals = [c.rank for c in cards if c.rank not in (Rank.TWO, Rank.JOKER)]
    return Counter(naturals).most_common(1)[0][0] if naturals else None


def _samba_suit(cards: list[ReadCard]) -> Suit | None:
    suits = [c.suit for c in cards if c.suit]
    return Counter(suits).most_common(1)[0][0] if suits else None


def _photos(photos: list[int], photo_count: int) -> list[int]:
    return sorted({p for p in photos if 1 <= p <= photo_count})
