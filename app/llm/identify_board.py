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

from app.cards import Card, Rank, Suit, card_label, parse_card_code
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
- Open melds area, in the middle of the table: melds still being built, spread out so \
each card's corner index shows. Canastas are on one side (each canasta is a column or \
fanned line of matching ranks); sambas are on the other side (suited runs).
- Scoring area, behind the team's open melds: past the melds, farther from the middle \
of the table and closer to the table's edge in front of one of the team's players. It \
holds the team's completed melds, each squared into a pile of stacked cards. Once a team \
has closed any meld it has a scoring area, so always look for both teams' scoring areas \
behind their meld areas before answering.
- The scoring area is always laid out as three columns side by side. Picture it the way \
its own team sees it, with that team's edge of the table at the bottom (if the photo was \
taken from the other side, mirror it). Then, from left to right:
  1. The 2,000-point column: completed sambas, canastas of seven 7s and canastas of \
seven wild cards.
  2. The 500-point column: clean canastas.
  3. The 300-point column: dirty canastas (with wild cards).
  Within a column the piles overlap, each covering most of the one before it so that \
only its top edge and corner index show. A column of piles can look like a run or a line \
of loose cards, but it is not an open meld: whenever you see two or three columns of \
overlapping piles next to each other (or a single pile beside them), that is a team's \
scoring area. The piles look thicker than single cards.
- For each scoring pile, report which column it sits in ("2000", "500" or "300"); that \
decides what kind of pile it is. Work out the columns from their position, not from the \
top cards: a samba's top card can be red or black, so colour doesn't tell a samba from a \
canasta. Also give the top card. If a column has only some of its piles visible, or you \
can't tell which column a pile is in, use "unknown" and say why in layout_issues only if \
the layout itself looks wrong.
- The table's conventions, which you can use to check yourself: jokers, 2s and 7s on top \
only appear in the 2,000-point column; piles in the 500-point column have a red card on \
top; piles in the 300-point column have a black card on top.
- The team's red-three pile (a squared pile with a red 3 on top) sits with its scoring \
area, usually at the top of a column. It is not a scoring pile.
- Telling open melds from scoring piles: open melds are fanned out so every card's \
corner index shows; scoring piles are squared stacks with only each pile's top card \
showing, arranged in overlapping columns. A fanned run in sequence (for example the 6, 7, \
8, 9 and 10 of hearts spread side by side) is an open samba even when it lies near a \
scoring area, so report it as an open meld and don't drop it. Treat cards as scoring \
piles only when they look stacked.
- Before answering, check each team: where are its melds, and where is its scoring area \
behind them? If a team has melds on the table but you've found no scoring piles for it, \
look again at the cards near the table edge behind its melds. If those are cut off by the \
frame, report them as scoring piles with cut_off=true (column "unknown" if you can't \
classify them) and request a photo of that team's scoring area.
- If what you see doesn't fit this layout (for example a black-topped pile in the clean \
group, a joker pile outside the 2,000-point group, or the groups out of order), still \
classify each pile as above and add one short note per problem to layout_issues, \
describing the pile by its position and top card. Leave layout_issues empty when the \
layout looks right.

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
- Cards on the table face every direction. When an index could be read two ways (a 6 \
or a 9 seen upside down), count the pips in the middle of the card to decide.
- For each open meld give its owner, its kind, and every visible card. List samba cards \
in sequence order. If a card is partly hidden or ambiguous, give your best reading and \
put its index in unsure_cards rather than leaving it out.
- For each scoring pile give its owner, its column and its top card.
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
is visible and readable across the photos. A team simply having no red-three pile is \
fine; don't request a photo just to look for one.
- Request another photo only for:
  - cards that run outside the frame or are covered (by a hand, an object or the \
photo's edge) in every photo so far; or
  - a scoring area whose piles you can't classify: ask for a closer photo of that \
team's scoring area, taken from that team's side; or
  - a team whose scoring area you can't find behind its melds although the team has \
melds on the table: ask for a photo of that team's scoring area (zone "scoring_piles"), \
taken from that team's side.
- Overlapping cards are normal: melds are fanned and scoring piles overlap by design. \
Don't request a photo because cards overlap if you can read their corner indexes; use a \
question about a specific card instead when one is ambiguous.
- For each gap, photo_requests says whose cards (team, or null if unknown), which zone, \
which team's side of the table the next photo should be taken from to see it best (or \
null if anywhere works), and a short reason describing what is missing by its position \
(for example: "The scoring piles along the bottom-right edge of photo 1 are cut off."). \
Don't write team names in the reason. Ask for as few photos as possible: one request \
per area that is actually cut off.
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


PileColumn = Literal["2000", "500", "300", "unknown"]


class LlmPile(BaseModel):
    owner: str = _OWNER
    column: PileColumn = Field(description="Which column of the scoring area the pile sits in.")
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
    layout_issues: list[str] = Field(description="Short notes where a scoring area doesn't fit the expected layout.")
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
    # Scoring areas that don't follow the table's layout convention (shown to the player).
    layout_issues: list[str] = []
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
    client: anthropic.AsyncAnthropic,
    photos: list[tuple[PreparedImage, TeamKey]],
    opts: LlmOptions,
    correction: Correction | None = None,
) -> StructuredResult[BoardReading]:
    raw = await parse_structured(
        client,
        opts,
        system=SYSTEM_PROMPT,
        content=build_content(photos) + correction_content(correction, "this table"),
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
        kind = meld_kind_from_cards(m.kind, cards)
        melds.append(
            Meld(
                kind=kind,
                rank=_canasta_rank(cards) if kind == "canasta" else None,
                suit=_samba_suit(cards) if kind == "samba" else None,
                cards=cards,
                cut_off=m.cut_off,
                photos=_photos(m.photos, photo_count),
            )
        )
    layout_issues = [i.strip() for i in out.layout_issues if i.strip()]
    for p in out.piles:
        top = parse_card_code(p.top_card, allow_unknown_suit=True) if p.top_card else None
        owner = owner_of(p.owner)
        category, issue = _check_pile(_category_from_column(p.column, top), top, owner)
        if issue and issue not in layout_issues:
            layout_issues.append(issue)
        group(owner).scoring_piles.append(
            Pile(
                category=category,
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
    # Safety net: a team with cut-off "melds" but no scoring piles found most likely has its
    # scoring area running out of the frame (pile columns misread as runs), so ask for it once.
    # A team with no cut-off cards and no piles may simply not have closed anything yet.
    for key, team in (("A", team_a), ("B", team_b)):
        asked = any(r.team == key and r.zone == "scoring_piles" for r in requests)
        if any(m.cut_off for m in team.open_melds) and not team.scoring_piles and not asked:
            requests.append(
                PhotoRequest(
                    team=key,  # type: ignore[arg-type]
                    zone="scoring_piles",
                    shoot_from_team=key,  # type: ignore[arg-type]
                    reason=(
                        "We couldn't find this team's scoring area behind its melds "
                        "(skip this if they haven't closed any melds)."
                    ),
                )
            )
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
        layout_issues=layout_issues,
        notes=out.notes,
    )


def _category_from_column(column: str, top: Card | None) -> PileCategory:
    """A scoring pile's kind follows from its column, plus its top card in the 2,000s."""
    if column == "500":
        return "clean"
    if column == "300":
        return "dirty"
    if column == "2000":
        if top is None:
            return "unknown"
        if top.rank in (Rank.JOKER, Rank.TWO):
            return "wild"
        if top.rank is Rank.SEVEN:
            return "sevens"
        return "samba"
    return "unknown"


TEAM_TOKEN = "{team:%s}"  # replaced with the team's name when shown to the player


def _check_pile(category: PileCategory, top: Card | None, owner: str) -> tuple[PileCategory, str | None]:
    """Apply the table's pile conventions: fill in what the top card makes certain, and
    flag piles that contradict the layout (clean = red top, dirty = black top, jokers and
    7s only in the 2,000-point group)."""
    if top is None:
        return category, None
    wild_top = top.rank in (Rank.JOKER, Rank.TWO)
    if category == "unknown":
        if wild_top:
            return "wild", None
        if top.rank is Rank.SEVEN:
            return "sevens", None
        return category, None

    whose = f"{TEAM_TOKEN % owner}'s" if owner in ("A", "B") else "A"
    card = card_label(top)
    if wild_top and category != "wild":
        return category, f"{whose} {category} pile has the {card} on top; wild cards on top belong in the 2,000s."
    red = top.suit in (Suit.HEARTS, Suit.DIAMONDS) if top.suit else None
    if category == "clean" and red is False:
        return (
            category,
            f"{whose} clean canasta pile has the black {card} on top; clean canastas should have a red card on top.",
        )
    if category == "dirty" and red is True:
        return (
            category,
            f"{whose} dirty canasta pile has the red {card} on top; dirty canastas should have a black card on top.",
        )
    return category, None


def _owner_key(raw: str) -> str:
    key = raw.strip().upper()
    return key.removeprefix("TEAM").strip() if key.startswith("TEAM") else key


def meld_kind_from_cards(said: MeldKind, cards: list[ReadCard]) -> MeldKind:
    """A meld's kind follows from its cards, so don't let a mislabel stand: matching ranks
    (with or without wilds) are a canasta, a same-suit run without wilds is a samba, and
    only wild cards make a wild canasta. The model's label is kept only when the cards
    can't decide (e.g. a single card at the edge of the photo)."""
    naturals = [c for c in cards if c.rank not in (Rank.TWO, Rank.JOKER)]
    if not naturals:
        return "wild_canasta"
    ranks = {c.rank for c in naturals}
    if len(ranks) == 1 and (len(cards) > 1 or said == "canasta"):
        return "canasta"
    suits = {c.suit for c in cards if c.suit}
    if len(naturals) == len(cards) and len(ranks) == len(cards) and len(suits) <= 1 and len(cards) > 1:
        return "samba"
    return said


def _canasta_rank(cards: list[ReadCard]) -> Rank | None:
    naturals = [c.rank for c in cards if c.rank not in (Rank.TWO, Rank.JOKER)]
    return Counter(naturals).most_common(1)[0][0] if naturals else None


def _samba_suit(cards: list[ReadCard]) -> Suit | None:
    suits = [c.suit for c in cards if c.suit]
    return Counter(suits).most_common(1)[0][0] if suits else None


def _photos(photos: list[int], photo_count: int) -> list[int]:
    return sorted({p for p in photos if 1 <= p <= photo_count})
