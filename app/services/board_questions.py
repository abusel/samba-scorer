"""Follow-up questions for a board scan, derived from the reading. No LLM calls.

A photo shows each scoring pile's top card but not what's underneath, so we ask the player
only for what the top card and the house rules can't tell us:

- 7s canasta pile          seven 7s                               -> nothing to ask
- clean canasta pile       7 natural cards of the top card's rank -> rank, only if the top card wasn't readable
- wild canasta pile        7 wild cards                           -> how many are jokers (the rest are 2s)
- dirty canasta pile       7 cards, naturals outnumber wilds      -> rank if unreadable, jokers, 2s
- samba pile               suit from the top card                 -> suit if unreadable, which run
- unknown pile             nothing                                -> what kind of pile, then that kind's questions
- red-three pile           whether the team has one               -> how many red threes
- unassigned cluster       its location                           -> which team, then its piles' questions

Questions are a pure function of (reading, team names, answers), so follow-ups appear as
soon as the answer they depend on is in, and answers that no longer apply drop away.
Question ids are stable for a given reading: "<owner>.<thing>", where owner is "A", "B",
or "U<n>" for the n-th unassigned cluster.
"""

from typing import Literal

from pydantic import BaseModel, StrictInt, StrictStr

from app.cards import Rank, Suit
from app.errors import AppError
from app.llm.card_schema import ReadCard
from app.llm.identify_board import BoardReading, Meld, Pile, PileCategory, TeamCards, TeamKey

PILE_SIZE = 7
MAX_DIRTY_WILDS = 3  # 7 cards with at least one more natural than wild
MAX_RED_THREES = 12  # six decks

AnswerValue = StrictInt | StrictStr

QuestionKind = Literal[
    "unassigned_owner",
    "pile_category",
    "pile_rank",
    "pile_suit",
    "samba_run",
    "wild_jokers",
    "dirty_jokers",
    "dirty_twos",
    "red_three_count",
]

CANASTA_RANKS = [Rank.ACE, *[Rank(r) for r in ("4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")]]
_RUN_ORDER = ["4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
# value -> (label, ranks in the run)
SAMBA_RUNS: dict[str, tuple[str, list[str]]] = {
    **{
        f"{_RUN_ORDER[i]}-{_RUN_ORDER[i + 6]}": (f"{_RUN_ORDER[i]} to {_RUN_ORDER[i + 6]}", _RUN_ORDER[i : i + 7])
        for i in range(len(_RUN_ORDER) - 6)
    },
    "super": ("Super samba (4 to A)", _RUN_ORDER),
}
_SUIT_SYMBOL = {Suit.HEARTS: "♥", Suit.DIAMONDS: "♦", Suit.CLUBS: "♣", Suit.SPADES: "♠"}
_CATEGORY_LABEL: dict[str, str] = {
    "samba": "samba",
    "sevens": "7s canasta",
    "wild": "wild canasta",
    "clean": "clean canasta",
    "dirty": "dirty canasta",
    "unknown": "unidentified",
}


class QuestionOption(BaseModel):
    value: str
    label: str


class Question(BaseModel):
    id: str
    kind: QuestionKind
    team: TeamKey | None  # whose cards this is about (None for "which team?" questions)
    pile_ref: str | None  # which scoring pile, matching ResolvedPile.ref
    prompt: str
    input: Literal["choice", "number"]
    options: list[QuestionOption] | None = None
    min: int | None = None
    max: int | None = None
    default: AnswerValue | None = None
    answer: AnswerValue | None = None


class ResolvedPile(BaseModel):
    ref: str
    category: PileCategory | None  # None until an unknown pile's kind is answered
    top_card: ReadCard | None
    rank: Rank | None = None
    suit: Suit | None = None
    run: str | None = None
    card_count: int | None = None
    naturals: int | None = None
    jokers: int | None = None
    twos: int | None = None
    resolved: bool = False  # every field scoring needs is known


class ResolvedTeam(BaseModel):
    key: TeamKey
    name: str
    open_melds: list[Meld]
    scoring_piles: list[ResolvedPile]
    red_threes: int | None


class ResolvedBoard(BaseModel):
    teams: list[ResolvedTeam]
    unassigned_pending: int  # clusters still waiting for a team
    complete: bool  # every question answered


class QuestionSet(BaseModel):
    questions: list[Question]
    remaining: int
    board: ResolvedBoard


def card_label(card: ReadCard) -> str:
    if card.rank is Rank.JOKER:
        return "joker"
    return f"{card.rank.value}{_SUIT_SYMBOL[card.suit] if card.suit else ''}"


class _Builder:
    def __init__(self, names: dict[str, str], answers: dict[str, AnswerValue]):
        self.names = names
        self.answers = answers
        self.questions: list[Question] = []

    def ask(self, q: Question) -> AnswerValue | None:
        """Record the question; return its answer only if it's a valid one."""
        value = self.answers.get(q.id)
        q.answer = value
        self.questions.append(q)
        return value if value is not None and _is_valid(q, value) else None

    def team_options(self) -> list[QuestionOption]:
        return [QuestionOption(value=k, label=self.names[k]) for k in ("A", "B")]

    def pile(self, ref: str, owner: TeamKey, pile: Pile) -> ResolvedPile:
        team = self.names[owner]
        out = ResolvedPile(ref=ref, category=None, top_card=pile.top_card)

        def describe(category: str) -> str:
            text = f"{team}'s {_CATEGORY_LABEL[category]} pile"
            return f"{text} with the {card_label(pile.top_card)} on top" if pile.top_card else text

        def q(suffix: str, kind: QuestionKind, prompt: str, **kw) -> Question:  # type: ignore[no-untyped-def]
            return Question(id=f"{ref}.{suffix}", kind=kind, team=owner, pile_ref=ref, prompt=prompt, **kw)

        category: str | None = pile.category
        if category == "unknown":
            category = self.ask(  # type: ignore[assignment]
                q(
                    "category",
                    "pile_category",
                    f"What kind of pile is {describe('unknown')}?",
                    input="choice",
                    options=[
                        QuestionOption(value=c, label=_CATEGORY_LABEL[c].capitalize())
                        for c in ("samba", "sevens", "wild", "clean", "dirty")
                    ],
                )
            )
            if category is None:
                return out
        out.category = category  # type: ignore[assignment]
        label = describe(category)
        top = pile.top_card

        if category == "sevens":
            out.rank, out.card_count, out.naturals, out.jokers, out.twos = Rank.SEVEN, PILE_SIZE, PILE_SIZE, 0, 0

        elif category in ("clean", "dirty"):
            if top and top.rank not in (Rank.TWO, Rank.JOKER):
                out.rank = top.rank
            else:
                answer = self.ask(
                    q(
                        "rank",
                        "pile_rank",
                        f"Which rank is {label}?",
                        input="choice",
                        options=[QuestionOption(value=r.value, label=r.value) for r in CANASTA_RANKS],
                    )
                )
                out.rank = Rank(answer) if answer is not None else None
            out.card_count = PILE_SIZE
            if category == "clean":
                out.naturals, out.jokers, out.twos = PILE_SIZE, 0, 0
            else:
                wild_range = {"input": "number", "min": 0, "max": MAX_DIRTY_WILDS}
                out.jokers = self.ask(q("jokers", "dirty_jokers", f"How many jokers are in {label}?", **wild_range))  # type: ignore[assignment]
                out.twos = self.ask(q("twos", "dirty_twos", f"How many 2s are in {label}?", **wild_range))  # type: ignore[assignment]
                if out.jokers is not None and out.twos is not None:
                    out.naturals = PILE_SIZE - out.jokers - out.twos

        elif category == "wild":
            out.card_count, out.naturals = PILE_SIZE, 0
            out.jokers = self.ask(  # type: ignore[assignment]
                q(
                    "jokers",
                    "wild_jokers",
                    f"How many jokers are in {label}? The rest are 2s.",
                    input="number",
                    min=0,
                    max=PILE_SIZE,
                )
            )
            if out.jokers is not None:
                out.twos = PILE_SIZE - out.jokers

        elif category == "samba":
            if top and top.suit:
                out.suit = top.suit
            else:
                answer = self.ask(
                    q(
                        "suit",
                        "pile_suit",
                        f"Which suit is {label}?",
                        input="choice",
                        options=[QuestionOption(value=s.value, label=f"{_SUIT_SYMBOL[s]} {s.value}") for s in Suit],
                    )
                )
                out.suit = Suit(answer) if answer is not None else None
            out.run = self.ask(  # type: ignore[assignment]
                q(
                    "run",
                    "samba_run",
                    f"Which cards are in {label}?",
                    input="choice",
                    options=[QuestionOption(value=v, label=lbl) for v, (lbl, _) in SAMBA_RUNS.items()],
                )
            )
            if out.run is not None:
                out.card_count = len(SAMBA_RUNS[out.run][1])
                out.naturals, out.jokers, out.twos = out.card_count, 0, 0

        out.resolved = all(v is not None for v in (out.card_count, out.naturals, out.jokers, out.twos)) and (
            out.rank is not None or out.suit is not None
        )
        return out


def build_questions(reading: BoardReading, names: dict[str, str], answers: dict[str, AnswerValue]) -> QuestionSet:
    b = _Builder(names, answers)
    sources: list[tuple[TeamKey, str, TeamCards]] = [("A", "A", reading.team_a), ("B", "B", reading.team_b)]

    pending = 0
    for i, cluster in enumerate(reading.unassigned):
        owner = b.ask(
            Question(
                id=f"U{i}.team",
                kind="unassigned_owner",
                team=None,
                pile_ref=None,
                prompt=f"Whose cards are these: {cluster.location}?",
                input="choice",
                options=b.team_options(),
            )
        )
        if owner is None:
            pending += 1
        else:
            sources.append((owner, f"U{i}", cluster))  # type: ignore[arg-type]

    teams = {
        k: ResolvedTeam(key=k, name=names[k], open_melds=[], scoring_piles=[], red_threes=None) for k in ("A", "B")
    }
    has_red_pile = {"A": False, "B": False}
    for owner, prefix, cards in sources:
        teams[owner].open_melds.extend(cards.open_melds)
        has_red_pile[owner] |= cards.red_three_pile is not None
        for j, pile in enumerate(cards.scoring_piles):
            teams[owner].scoring_piles.append(b.pile(f"{prefix}.p{j}", owner, pile))

    for key in ("A", "B"):
        name = names[key]
        prompt = (
            f"How many red 3s are in {name}'s red-three pile?"
            if has_red_pile[key]
            else f"How many red 3s does {name} have? We didn't see a red-three pile."
        )
        teams[key].red_threes = b.ask(  # type: ignore[assignment]
            Question(
                id=f"{key}.red_threes",
                kind="red_three_count",
                team=key,  # type: ignore[arg-type]
                pile_ref=None,
                prompt=prompt,
                input="number",
                min=1 if has_red_pile[key] else 0,
                max=MAX_RED_THREES,
                default=None if has_red_pile[key] else 0,
            )
        )

    remaining = sum(q.answer is None for q in b.questions)
    return QuestionSet(
        questions=b.questions,
        remaining=remaining,
        board=ResolvedBoard(teams=list(teams.values()), unassigned_pending=pending, complete=remaining == 0),
    )


def apply_answers(
    reading: BoardReading,
    names: dict[str, str],
    current: dict[str, AnswerValue],
    updates: dict[str, AnswerValue | None],
) -> dict[str, AnswerValue]:
    """Validate `updates` (None clears an answer) and return the new answer set.

    Raises AppError(422) for unknown questions, out-of-range values, or impossible piles.
    Answers to questions that no longer apply (e.g. a pile's kind was changed) are dropped.
    """
    merged = dict(current)
    for qid, value in updates.items():
        if value is None:
            merged.pop(qid, None)
        else:
            merged[qid] = value

    qset = build_questions(reading, names, merged)
    by_id = {q.id: q for q in qset.questions}
    for qid, value in updates.items():
        question = by_id.get(qid)
        if question is None:
            raise AppError(422, "unknown_question", f"There's no question {qid!r} for this board.", {"question": qid})
        if value is not None and not _is_valid(question, value):
            raise AppError(422, "invalid_answer", _invalid_message(question), {"question": qid})

    for team in qset.board.teams:
        for pile in team.scoring_piles:
            if pile.category == "dirty" and pile.jokers is not None and pile.twos is not None:
                if not 1 <= pile.jokers + pile.twos <= MAX_DIRTY_WILDS:
                    raise AppError(
                        422,
                        "invalid_answer",
                        f"A dirty canasta has 1 to {MAX_DIRTY_WILDS} wild cards (jokers plus 2s).",
                        {"question": f"{pile.ref}.jokers"},
                    )

    return {qid: v for qid, v in merged.items() if qid in by_id}


def _is_valid(q: Question, value: AnswerValue) -> bool:
    if q.input == "choice":
        return isinstance(value, str) and any(o.value == value for o in q.options or [])
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and (q.min is None or value >= q.min)
        and (q.max is None or value <= q.max)
    )


def _invalid_message(q: Question) -> str:
    if q.input == "choice":
        return "Pick one of: " + ", ".join(o.value for o in q.options or []) + "."
    return f"Enter a whole number from {q.min} to {q.max}."
