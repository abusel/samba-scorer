"""Shared follow-up question machinery for hand and board scans.

Questions come from two places, both answered by the player and applied without the LLM:
- the model, which can ask about a specific card it couldn't read ("which card is this?",
  "how many are stacked here?") alongside its reading, and
- rules over the reading (scoring-pile contents, red threes, cut-off melds, team ownership).

A scan's questions are a pure function of (reading, answers): follow-ups appear once the
answer they depend on is in, and answers that no longer apply are dropped.
"""

from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, StrictInt, StrictStr

from app.cards import Card, Rank, Suit
from app.errors import AppError

AnswerValue = StrictInt | StrictStr

QuestionKind = Literal[
    # model-asked, about one card
    "which_card",
    "how_many",
    # rule-based
    "unassigned_owner",
    "pile_category",
    "pile_rank",
    "pile_suit",
    "samba_run",
    "wild_jokers",
    "dirty_jokers",
    "dirty_twos",
    "red_three_count",
    "meld_naturals",
    "meld_jokers",
    "meld_twos",
    "samba_low",
    "samba_high",
]


class QuestionOption(BaseModel):
    value: str
    label: str


class Question(BaseModel):
    id: str
    kind: QuestionKind
    team: Literal["A", "B"] | None = None  # whose cards this is about, when known
    # What it's about: a card ("c3", "A.m1.c2"), a meld ("A.m1"), a pile ("A.p0"), or None.
    target: str | None = None
    prompt: str
    # Why the model asked, when it did (e.g. "partly covered by the joker").
    reason: str | None = None
    # choice: one of `options`. number: whole number in [min, max]. card: a card code such as
    # "10H", "KS" or "JOKER"; `options` are suggestions, any card is accepted.
    input: Literal["choice", "number", "card"]
    options: list[QuestionOption] | None = None
    min: int | None = None
    max: int | None = None
    default: AnswerValue | None = None
    answer: AnswerValue | None = None


# ---- Cards as answer values ----

SUIT_SYMBOL = {Suit.HEARTS: "♥", Suit.DIAMONDS: "♦", Suit.CLUBS: "♣", Suit.SPADES: "♠"}
_SUIT_CODE = {Suit.HEARTS: "H", Suit.DIAMONDS: "D", Suit.CLUBS: "C", Suit.SPADES: "S"}
_CODE_SUIT = {v: k for k, v in _SUIT_CODE.items()}


def card_label(card: Card) -> str:
    if card.rank is Rank.JOKER:
        return "joker"
    return f"{card.rank.value}{SUIT_SYMBOL[card.suit] if card.suit else ''}"


def card_code(card: Card) -> str:
    if card.rank is Rank.JOKER:
        return "JOKER"
    return f"{card.rank.value}{_SUIT_CODE[card.suit] if card.suit else ''}"


def parse_card_code(code: str) -> Card | None:
    code = code.strip().upper()
    if code == "JOKER":
        return Card(rank=Rank.JOKER)
    if len(code) < 2 or code[-1] not in _CODE_SUIT:
        return None
    try:
        rank = Rank(code[:-1])
    except ValueError:
        return None
    return None if rank is Rank.JOKER else Card(rank=rank, suit=_CODE_SUIT[code[-1]])


def card_options(cards: list[Card]) -> list[QuestionOption]:
    seen: dict[str, QuestionOption] = {}
    for c in cards:
        seen.setdefault(card_code(c), QuestionOption(value=card_code(c), label=card_label(c)))
    return list(seen.values())


# ---- Validation ----


def is_valid(q: Question, value: AnswerValue) -> bool:
    if q.input == "choice":
        return isinstance(value, str) and any(o.value == value for o in q.options or [])
    if q.input == "card":
        return isinstance(value, str) and parse_card_code(value) is not None
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and (q.min is None or value >= q.min)
        and (q.max is None or value <= q.max)
    )


def invalid_message(q: Question) -> str:
    if q.input == "choice":
        return "Pick one of: " + ", ".join(o.value for o in q.options or []) + "."
    if q.input == "card":
        return 'Enter a card like "10H", "KS" or "JOKER".'
    return f"Enter a whole number from {q.min} to {q.max}."


class QuestionCollector:
    """Accumulates questions while a reading is resolved against the current answers."""

    def __init__(self, answers: dict[str, AnswerValue]):
        self.answers = answers
        self.questions: list[Question] = []

    def ask(self, q: Question) -> AnswerValue | None:
        """Record the question; return its answer only if it's a valid one."""
        value = self.answers.get(q.id)
        q.answer = value
        self.questions.append(q)
        return value if value is not None and is_valid(q, value) else None

    def ask_card(self, q: Question) -> Card | None:
        value = self.ask(q)
        return parse_card_code(value) if isinstance(value, str) else None

    @property
    def remaining(self) -> int:
        return sum(q.answer is None for q in self.questions)


def apply_answers[R](
    build: Callable[[dict[str, AnswerValue]], tuple[list[Question], R]],
    current: dict[str, AnswerValue],
    updates: dict[str, AnswerValue | None],
    check: Callable[[R], None] | None = None,
) -> dict[str, AnswerValue]:
    """Validate `updates` (None clears an answer) and return the new answer set.

    `build(answers)` regenerates the questions and resolved state; `check(resolved)` raises
    AppError for combinations that can't be right. Raises AppError(422) for unknown
    questions or bad values. Answers to questions that no longer apply are dropped.
    """
    merged = dict(current)
    for qid, value in updates.items():
        if value is None:
            merged.pop(qid, None)
        else:
            merged[qid] = value

    questions, resolved = build(merged)
    by_id = {q.id: q for q in questions}
    for qid, value in updates.items():
        question = by_id.get(qid)
        if question is None:
            raise AppError(422, "unknown_question", f"There's no question {qid!r} for this scan.", {"question": qid})
        if value is not None and not is_valid(question, value):
            raise AppError(422, "invalid_answer", invalid_message(question), {"question": qid})
    if check:
        check(resolved)
    return {qid: v for qid, v in merged.items() if qid in by_id}
