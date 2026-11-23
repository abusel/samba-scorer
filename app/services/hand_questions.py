"""Follow-up questions for a hand scan. No LLM calls.

The model asks about specific cards it couldn't settle ("which card is this?" / "how many
are stacked here?"); any low-confidence card it didn't ask about gets a "which card?"
question too. Answers patch the hand directly.
"""

from pydantic import BaseModel

from app.cards import Card, Rank, Suit, score_key
from app.llm.card_schema import CardQuestion, ReadCard
from app.llm.identify_hand import HandReading
from app.services.questions import (
    AnswerValue,
    Question,
    QuestionCollector,
    apply_answers,
    card_code,
    card_label,
    card_options,
)

MAX_IDENTICAL = 6  # six decks: at most six copies of a suited card
MAX_JOKERS = 12


class ResolvedCard(Card):
    answered: bool  # identity or count came from the player


class ResolvedHand(BaseModel):
    cards: list[ResolvedCard]
    card_count: int
    complete: bool  # every question answered


class HandQuestionSet(BaseModel):
    questions: list[Question]
    remaining: int
    hand: ResolvedHand


def answer_matters(read: Card, candidates: list[Card]) -> bool:
    """Whether settling "which card is this?" can change the score.

    Points depend on rank (and a 3's colour), so "A♦ or A♥?" isn't worth asking.
    """
    keys = {score_key(read), *(score_key(c) for c in candidates)}
    return len(keys) > 1 or "3-unknown" in keys


def card_questions_by_index(cards: list[ReadCard], asked: list[CardQuestion]) -> dict[int, dict[str, CardQuestion]]:
    """The model's questions per card (one per kind) that can change the score.

    An unsure card the model didn't ask about keeps its best reading, except a 3, whose
    colour decides whether it costs 5 or 100 in a rack.
    """
    by_index: dict[int, dict[str, CardQuestion]] = {}
    for q in asked:
        if q.kind == "which_card" and not answer_matters(cards[q.card_index], q.candidates):
            continue
        by_index.setdefault(q.card_index, {}).setdefault(q.kind, q)
    for i, card in enumerate(cards):
        if card.confidence == "low" and i not in by_index and card.rank is Rank.THREE:
            read = [Card(rank=card.rank, suit=card.suit)] if card.suit else []
            others = [Card(rank=Rank.THREE, suit=s) for s in (Suit.HEARTS, Suit.CLUBS) if s != card.suit]
            by_index[i] = {
                "which_card": CardQuestion(
                    kind="which_card",
                    card_index=i,
                    candidates=read + others,
                    reason="A red 3 left in a rack costs 100, a black 3 costs 5.",
                )
            }
    return by_index


def resolve_card(
    c: QuestionCollector,
    card: ReadCard,
    questions: dict[str, CardQuestion],
    *,
    qid_prefix: str,
    where: str,
    team: str | None = None,
) -> list[ResolvedCard]:
    """Ask this card's questions and return it as resolved: patched identity, repeated `count` times."""
    face = Card(rank=card.rank, suit=card.suit)
    answered = False
    if q := questions.get("which_card"):
        candidates = q.candidates or [face]
        picked = c.ask_card(
            Question(
                id=f"{qid_prefix}.card",
                kind="which_card",
                team=team,  # type: ignore[arg-type]
                target=qid_prefix,
                prompt=f"Which card is {where}? We read it as the {card_label(face)}.",
                reason=q.reason,
                input="card",
                options=card_options(candidates),
                default=card_code(candidates[0]),
            )
        )
        if picked:
            face, answered = picked, True
    copies = 1
    if q := questions.get("how_many"):
        count = c.ask(
            Question(
                id=f"{qid_prefix}.count",
                kind="how_many",
                team=team,  # type: ignore[arg-type]
                target=qid_prefix,
                prompt=f"How many {card_label(face)} are stacked at {where}?",
                reason=q.reason,
                input="number",
                min=1,
                max=MAX_JOKERS if face.rank is Rank.JOKER else MAX_IDENTICAL,
                default=1,
            )
        )
        if isinstance(count, int):
            copies, answered = count, True
    return [ResolvedCard(rank=face.rank, suit=face.suit, answered=answered) for _ in range(copies)]


def _build(reading: HandReading, answers: dict[str, AnswerValue]) -> tuple[list[Question], ResolvedHand]:
    c = QuestionCollector(answers)
    by_index = card_questions_by_index(reading.cards, reading.questions)
    cards: list[ResolvedCard] = []
    for i, card in enumerate(reading.cards):
        cards += resolve_card(c, card, by_index.get(i, {}), qid_prefix=f"c{i}", where=f"card {i + 1} from the left")
    return c.questions, ResolvedHand(cards=cards, card_count=len(cards), complete=c.remaining == 0)


def build_hand_questions(reading: HandReading, answers: dict[str, AnswerValue]) -> HandQuestionSet:
    questions, hand = _build(reading, answers)
    return HandQuestionSet(questions=questions, remaining=sum(q.answer is None for q in questions), hand=hand)


def apply_hand_answers(
    reading: HandReading, current: dict[str, AnswerValue], updates: dict[str, AnswerValue | None]
) -> dict[str, AnswerValue]:
    return apply_answers(lambda a: _build(reading, a), current, updates)
