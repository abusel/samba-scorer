"""Round scoring. Pure functions over resolved readings; no database, no LLM.

House rules (allsamba.com, confirmed against the table's score sheet):

Per team, for the round:
  + bonus for each closed scoring pile:
      clean canasta 500, dirty canasta 300, 7s canasta 2,000, wild canasta 2,000,
      samba 2,000, super samba 3,000 (super-samba rounds only)
  + 100 per red 3 laid down
  + 100 for each player who cut exactly 30 (a perfect cut)
  + 2,000 for going out
  + face value of every card on the table (scoring piles and open melds)
  - face value of every card left in the team's racks; a red 3 left in a rack is -100,
    a black 3 is -5
  + manual adjustments (e.g. an unopened Foot, which isn't counted automatically)

Face values: joker 50, 2 and A 20, K-8 10, 7-4 5.
An open (unclosed) samba earns no bonus, but its cards count at face value.
In a super-samba round, a team that hasn't closed a super samba gets no bonus for its
closed sambas.

Anything the score depends on but doesn't know yet (an unanswered question, an
unassigned cluster) is listed in `missing` and counted as 0 meanwhile.
"""

from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field

from app.cards import Rank, Suit
from app.llm.identify_board import TeamKey
from app.services.board_questions import SAMBA_RUNS, ResolvedBoard, ResolvedMeld, ResolvedPile
from app.services.hand_questions import ResolvedHand

PILE_BONUS = {"clean": 500, "dirty": 300, "sevens": 2000, "wild": 2000, "samba": 2000, "super_samba": 3000}
RED_THREE_BONUS = 100
RED_THREE_IN_HAND = 100  # subtracted
BLACK_THREE_IN_HAND = 5  # subtracted
PERFECT_CUT_BONUS = 100
GOING_OUT_BONUS = 2000
# What a team must have closed to go out (plus one super samba in super-samba rounds).
GO_OUT_REQUIREMENTS = {"clean": 5, "dirty": 1, "sevens": 1, "wild": 1, "samba": 1}

_LABEL = {
    "clean": "clean canasta",
    "dirty": "dirty canasta",
    "sevens": "7s canasta",
    "wild": "wild canasta",
    "samba": "samba",
    "super_samba": "super samba",
}


def card_value(rank: Rank) -> int:
    if rank is Rank.JOKER:
        return 50
    if rank in (Rank.TWO, Rank.ACE):
        return 20
    if rank in (Rank.KING, Rank.QUEEN, Rank.JACK, Rank.TEN, Rank.NINE, Rank.EIGHT):
        return 10
    return 5  # 7-4 (and black 3s, which only matter in a rack)


# ---- inputs ----


class Adjustment(BaseModel):
    team: TeamKey
    points: int = Field(ge=-100_000, le=100_000)
    note: str = Field(min_length=1, max_length=200)


class PerfectCut(BaseModel):
    """A player who cut exactly 30 cards; earns their team 100. Several can in one round."""

    team: TeamKey
    player: str | None = Field(default=None, max_length=40)


class RoundInputs(BaseModel):
    super_samba_round: bool = False
    went_out: TeamKey | None = None
    perfect_cuts: list[PerfectCut] = Field(default=[], max_length=4)
    adjustments: list[Adjustment] = []


class ScoredHand(BaseModel):
    team: TeamKey
    label: str  # e.g. the player's name, for line items
    hand: ResolvedHand


# ---- output ----

LineKind = Literal["pile_bonus", "red_threes", "perfect_cut", "going_out", "table_cards", "rack_cards", "adjustment"]


class LineItem(BaseModel):
    kind: LineKind
    label: str
    points: int


class TeamScore(BaseModel):
    key: TeamKey
    name: str
    bonus_points: int  # piles, red 3s, perfect cut, going out
    table_points: int  # face value of cards on the table
    rack_points: int  # negative: cards left in racks
    adjustment_points: int
    total: int
    lines: list[LineItem]
    # Closed piles by kind, and whether that meets the going-out requirement.
    closed: dict[str, int]
    can_go_out: bool
    missing: list[str]


class RoundScore(BaseModel):
    teams: list[TeamScore]
    complete: bool  # nothing in `missing`; every number is final
    missing: list[str]
    warnings: list[str]


# ---- scoring ----


def score_round(board: ResolvedBoard, hands: list[ScoredHand], inputs: RoundInputs) -> RoundScore:
    warnings: list[str] = []
    missing: list[str] = []
    if not board.complete:
        missing.append("There are unanswered questions about the table.")
    if board.unassigned_pending:
        missing.append(f"{board.unassigned_pending} group(s) of cards on the table haven't been assigned to a team.")

    teams = []
    for team in board.teams:
        ts = _score_team(team.key, team.name, team.scoring_piles, team.open_melds, team.red_threes, inputs, warnings)
        for h in (h for h in hands if h.team == team.key):
            points, unknown = _rack_points(h.hand)
            ts.lines.append(LineItem(kind="rack_cards", label=f"Cards left in {h.label}'s rack", points=-points))
            ts.missing += [f"{team.name}: {u} in {h.label}'s rack" for u in unknown]
            if not h.hand.complete:
                ts.missing.append(f"{team.name}: unanswered questions about {h.label}'s rack")
        for adj in (a for a in inputs.adjustments if a.team == team.key):
            ts.lines.append(LineItem(kind="adjustment", label=adj.note, points=adj.points))
        teams.append(_totals(ts))

    if inputs.went_out:
        out_team = next(t for t in teams if t.key == inputs.went_out)
        if not out_team.can_go_out:
            short = _go_out_shortfall(out_team.closed, inputs.super_samba_round)
            warnings.append(f"{out_team.name} is marked as going out but hasn't closed {short}.")

    for t in teams:
        missing += t.missing
    return RoundScore(teams=teams, complete=not missing, missing=missing, warnings=warnings)


def _score_team(
    key: TeamKey,
    name: str,
    piles: list[ResolvedPile],
    melds: list[ResolvedMeld],
    red_threes: int | None,
    inputs: RoundInputs,
    warnings: list[str],
) -> TeamScore:
    lines: list[LineItem] = []
    missing: list[str] = []
    closed: Counter[str] = Counter()

    kinds = [_pile_kind(p, inputs.super_samba_round, warnings, name) for p in piles]
    has_super = "super_samba" in kinds
    for pile, kind in zip(piles, kinds, strict=True):
        if kind is None:
            missing.append(f"{name}: what kind of pile one scoring pile is")
            continue
        closed[kind] += 1
        bonus = PILE_BONUS[kind]
        label = f"Closed {_LABEL[kind]}{_pile_suffix(pile)}"
        if kind == "samba" and inputs.super_samba_round and not has_super:
            bonus, label = 0, label + " (no bonus: no super samba closed this round)"
        lines.append(LineItem(kind="pile_bonus", label=label, points=bonus))

        value = _pile_face_value(pile)
        if value is None:
            missing.append(f"{name}: the cards in the {_LABEL[kind]} pile{_pile_suffix(pile)}")
        else:
            lines.append(
                LineItem(kind="table_cards", label=f"Cards in the {_LABEL[kind]}{_pile_suffix(pile)}", points=value)
            )

    for meld in melds:
        value = _meld_face_value(meld)
        label = f"Cards in open {_meld_label(meld)}"
        if value is None and meld.cut_off and meld.kind == "unclear":
            # No question can pin down a meld of unknown kind, so count what's visible
            # rather than leave the round unfinishable, and say so.
            value = sum(card_value(c.rank) for c in meld.cards)
            label += " (visible cards only)"
            warnings.append(
                f"Part of {name}'s {_meld_label(meld)} was out of view; only its visible cards were counted. "
                "Add an adjustment if it had more."
            )
        if value is None:
            missing.append(f"{name}: the cards in open {_meld_label(meld)}")
        else:
            lines.append(LineItem(kind="table_cards", label=label, points=value))

    if red_threes is None:
        missing.append(f"{name}: how many red 3s")
    elif red_threes:
        lines.append(LineItem(kind="red_threes", label=f"{red_threes} red 3s", points=red_threes * RED_THREE_BONUS))
    for cut in (c for c in inputs.perfect_cuts if c.team == key):
        label = f"Perfect cut ({cut.player})" if cut.player else "Perfect cut"
        lines.append(LineItem(kind="perfect_cut", label=label, points=PERFECT_CUT_BONUS))
    if inputs.went_out == key:
        lines.append(LineItem(kind="going_out", label="Went out", points=GOING_OUT_BONUS))

    closed_dict = dict(closed)
    return TeamScore(
        key=key,
        name=name,
        bonus_points=0,
        table_points=0,
        rack_points=0,
        adjustment_points=0,
        total=0,
        lines=lines,
        closed=closed_dict,
        can_go_out=not _go_out_shortfall(closed_dict, inputs.super_samba_round),
        missing=missing,
    )


def _totals(ts: TeamScore) -> TeamScore:
    def total(*kinds: str) -> int:
        return sum(line.points for line in ts.lines if line.kind in kinds)

    ts.bonus_points = total("pile_bonus", "red_threes", "perfect_cut", "going_out")
    ts.table_points = total("table_cards")
    ts.rack_points = total("rack_cards")
    ts.adjustment_points = total("adjustment")
    ts.total = ts.bonus_points + ts.table_points + ts.rack_points + ts.adjustment_points
    return ts


def _pile_kind(pile: ResolvedPile, super_round: bool, warnings: list[str], team: str) -> str | None:
    if pile.category in (None, "unknown"):
        return None
    if pile.category == "samba" and pile.run == "super":
        if not super_round:
            warnings.append(f"{team} has a super samba pile outside a super-samba round; scored as a samba.")
            return "samba"
        return "super_samba"
    return pile.category


def _pile_face_value(pile: ResolvedPile) -> int | None:
    if pile.category == "samba":
        if pile.run is None:
            return None
        return sum(card_value(Rank(r)) for r in SAMBA_RUNS[pile.run][1])
    if pile.category == "sevens":
        return 7 * card_value(Rank.SEVEN)
    if None in (pile.naturals, pile.jokers, pile.twos):
        return None
    if pile.naturals and pile.rank is None:
        return None
    naturals = pile.naturals * card_value(pile.rank) if pile.naturals else 0  # type: ignore[arg-type]
    return naturals + pile.jokers * card_value(Rank.JOKER) + pile.twos * card_value(Rank.TWO)  # type: ignore[operator]


def _meld_face_value(meld: ResolvedMeld) -> int | None:
    if not meld.cut_off:
        return sum(card_value(c.rank) for c in meld.cards)
    # Cut off: rely on the answered totals.
    if meld.kind == "samba":
        return sum(card_value(r) for r in meld.run_ranks) if meld.run_ranks else None
    if None in (meld.naturals, meld.jokers, meld.twos):
        return None
    if meld.kind == "canasta":
        if meld.rank is None:
            return None
        return meld.naturals * card_value(meld.rank) + meld.jokers * 50 + meld.twos * 20  # type: ignore[operator]
    if meld.kind == "wild_canasta":
        return meld.jokers * 50 + meld.twos * 20  # type: ignore[operator]
    return None


def _rack_points(hand: ResolvedHand) -> tuple[int, list[str]]:
    """Points to subtract for cards left in a rack, and anything that couldn't be valued."""
    points, unknown = 0, []
    for c in hand.cards:
        if c.rank is Rank.THREE:
            if c.suit is None:
                unknown.append("the color of a 3")
            elif c.suit in (Suit.HEARTS, Suit.DIAMONDS):
                points += RED_THREE_IN_HAND
            else:
                points += BLACK_THREE_IN_HAND
        else:
            points += card_value(c.rank)
    return points, unknown


def _go_out_shortfall(closed: dict[str, int], super_round: bool) -> str:
    need = dict(GO_OUT_REQUIREMENTS)
    if super_round:
        need["super_samba"] = 1
    short = [
        f"{n - closed.get(k, 0)} more {_LABEL[k]}{'s' if n - closed.get(k, 0) > 1 else ''}"
        for k, n in need.items()
        if closed.get(k, 0) < n
    ]
    return ", ".join(short)


def _pile_suffix(pile: ResolvedPile) -> str:
    if pile.category == "samba" and pile.suit:
        return f" ({pile.suit.value})"
    if pile.rank and pile.category in ("clean", "dirty"):
        return f" ({pile.rank.value}s)"
    return ""


def _meld_label(meld: ResolvedMeld) -> str:
    if meld.kind == "canasta" and meld.rank:
        return f"{meld.rank.value}s canasta"
    if meld.kind == "samba" and meld.suit:
        return f"{meld.suit.value} samba"
    return "wild canasta" if meld.kind == "wild_canasta" else "unclear meld"
