"""Follow-up questions for a board scan. No LLM calls.

Scoring piles: a photo shows each pile's top card but not what's underneath, so we ask only
what the top card and the house rules can't tell us:

- 7s canasta pile          seven 7s                               -> nothing to ask
- clean canasta pile       7 natural cards of the top card's rank -> rank, only if the top card wasn't readable
- wild canasta pile        7 wild cards                           -> how many are jokers (the rest are 2s)
- dirty canasta pile       7 cards, naturals outnumber wilds      -> rank if unreadable, jokers, 2s
- samba pile               suit from the top card                 -> suit if unreadable, which run
- unknown pile             nothing                                -> what kind of pile, then that kind's questions
- red-three pile           whether the team has one               -> how many red threes
- unassigned cluster       its location                           -> which team, then everything above for it

Open melds: the model asks about specific cards it couldn't settle ("which card is this?",
"how many are stacked here?"), unsure cards it didn't ask about get "which card?", and a
meld still cut off gets totals (canastas: naturals / jokers / 2s; sambas: lowest and
highest card).

Question ids are stable for a given reading: "<owner>.<thing>", where owner is "A", "B",
or "U<n>" for the n-th unassigned cluster; "p<j>" is a scoring pile, "m<j>" an open meld,
"m<j>.c<k>" a card in it.
"""

from pydantic import BaseModel

from app.cards import SUIT_SYMBOL, Rank, Suit
from app.errors import AppError
from app.llm.card_schema import ReadCard
from app.llm.identify_board import BoardReading, Meld, MeldKind, Pile, PileCategory, TeamCards, TeamKey
from app.services.hand_questions import ResolvedCard, card_questions_by_index, resolve_card
from app.services.questions import (
    AnswerValue,
    Question,
    QuestionCollector,
    QuestionKind,
    QuestionOption,
    card_label,
)
from app.services.questions import apply_answers as _apply_answers

PILE_SIZE = 7
PILE_KINDS = ("samba", "sevens", "wild", "clean", "dirty")
MAX_DIRTY_WILDS = 3  # 7 cards with at least one more natural than wild
MAX_RED_THREES = 12  # six decks
MAX_OF_A_RANK = 24  # six decks x four suits
MAX_JOKERS = 12

CANASTA_RANKS = [Rank.ACE, *[Rank(r) for r in ("4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")]]
RUN_ORDER = ["4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
# value -> (label, ranks in the run)
SAMBA_RUNS: dict[str, tuple[str, list[str]]] = {
    **{
        f"{RUN_ORDER[i]}-{RUN_ORDER[i + 6]}": (f"{RUN_ORDER[i]} to {RUN_ORDER[i + 6]}", RUN_ORDER[i : i + 7])
        for i in range(len(RUN_ORDER) - 6)
    },
    "super": ("Super samba (4 to A)", RUN_ORDER),
}
_CATEGORY_LABEL: dict[str, str] = {
    "samba": "samba",
    "sevens": "7s canasta",
    "wild": "wild canasta",
    "clean": "clean canasta",
    "dirty": "dirty canasta",
    "unknown": "unidentified",
}
_WILD = (Rank.TWO, Rank.JOKER)


class ResolvedPile(BaseModel):
    ref: str
    category: PileCategory | None  # None until an unknown pile's kind is answered
    top_card: ReadCard | None
    cut_off: bool = False
    corrected: bool = False  # the player changed the kind the photo reading gave it
    rank: Rank | None = None
    suit: Suit | None = None
    run: str | None = None
    card_count: int | None = None
    naturals: int | None = None
    jokers: int | None = None
    twos: int | None = None
    resolved: bool = False  # every field scoring needs is known


class ResolvedMeld(BaseModel):
    ref: str
    kind: MeldKind
    rank: Rank | None
    suit: Suit | None
    # Cards we know individually (seen, with answers applied). For a cut-off meld the
    # totals below can be larger than this list.
    cards: list[ResolvedCard]
    cut_off: bool
    # Cut-off sambas: the full run once its lowest and highest cards are answered.
    run_ranks: list[Rank] | None = None
    card_count: int | None
    naturals: int | None
    jokers: int | None
    twos: int | None
    resolved: bool  # every question about this meld answered


class ResolvedTeam(BaseModel):
    key: TeamKey
    name: str
    open_melds: list[ResolvedMeld]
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


class _Builder(QuestionCollector):
    def __init__(self, reading: BoardReading, names: dict[str, str], answers: dict[str, AnswerValue]):
        super().__init__(answers)
        self.reading = reading
        self.names = names
        self.meld_questions = {}
        for q in reading.questions:
            self.meld_questions.setdefault((q.owner, q.meld_index), []).append(q)

    # ---- scoring piles ----

    def pile(self, ref: str, owner: TeamKey, pile: Pile) -> ResolvedPile:
        team = self.names[owner]
        out = ResolvedPile(ref=ref, category=None, top_card=pile.top_card, cut_off=pile.cut_off)

        def describe(category: str) -> str:
            text = f"{team}'s {_CATEGORY_LABEL[category]} pile"
            return f"{text} with the {card_label(pile.top_card)} on top" if pile.top_card else text

        def q(suffix: str, kind: QuestionKind, prompt: str, **kw) -> Question:  # type: ignore[no-untyped-def]
            return Question(id=f"{ref}.{suffix}", kind=kind, team=owner, target=ref, prompt=prompt, **kw)

        category: str | None = pile.category
        # The player can correct the kind of any pile (stored like the unknown-pile answer).
        correction = self.answers.get(f"{ref}.category")
        if category != "unknown" and correction in PILE_KINDS and correction != category:
            category, out.corrected = correction, True
        if category == "unknown":
            category = self.ask(  # type: ignore[assignment]
                q(
                    "category",
                    "pile_category",
                    f"What kind of pile is {describe('unknown')}?",
                    input="choice",
                    options=[QuestionOption(value=c, label=_CATEGORY_LABEL[c].capitalize()) for c in PILE_KINDS],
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
            if top and top.rank not in _WILD:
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
                answer = self.ask(q("suit", "pile_suit", f"Which suit is {label}?", **_suit_choice()))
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

    # ---- open melds ----

    def meld(self, prefix: str, index: int, owner: TeamKey, meld: Meld) -> ResolvedMeld:
        ref = f"{prefix}.m{index}"
        label = _meld_label(self.names[owner], meld)
        before = len(self.questions)

        asked = self.meld_questions.get((prefix, index), [])
        by_card = card_questions_by_index(meld.cards, asked)
        cards: list[ResolvedCard] = []
        for k, card in enumerate(meld.cards):
            cards += resolve_card(
                self,
                card,
                by_card.get(k, {}),
                qid_prefix=f"{ref}.c{k}",
                where=f"card {k + 1} in {label}",
                team=owner,
            )

        seen_naturals = sum(c.rank not in _WILD for c in cards)
        seen_jokers = sum(c.rank is Rank.JOKER for c in cards)
        seen_twos = sum(c.rank is Rank.TWO for c in cards)
        naturals, jokers, twos = seen_naturals, seen_jokers, seen_twos
        run_ranks: list[Rank] | None = None

        if meld.cut_off and meld.kind in ("canasta", "wild_canasta"):
            # Part of the meld is out of view: ask for its totals, at least what we can see.
            def total(suffix: str, kind: QuestionKind, what: str, seen: int, cap: int) -> int | None:
                value = self.ask(
                    Question(
                        id=f"{ref}.{suffix}",
                        kind=kind,
                        team=owner,
                        target=ref,
                        prompt=f"Part of {label} is out of view. How many {what} are in it in total?",
                        reason=f"We can see {seen}.",
                        input="number",
                        min=seen,
                        max=cap,
                        default=seen,
                    )
                )
                return value if isinstance(value, int) else None

            if meld.kind == "canasta":
                # House rule: a canasta on the table has no wild cards beyond the ones you
                # can see, so only its natural count is asked.
                rank_text = f"{meld.rank.value}s" if meld.rank else "natural cards"
                naturals = total("naturals", "meld_naturals", rank_text, seen_naturals, MAX_OF_A_RANK)
            else:
                jokers = total("jokers", "meld_jokers", "jokers", seen_jokers, MAX_JOKERS)
                twos = total("twos", "meld_twos", "2s", seen_twos, MAX_OF_A_RANK)

        elif meld.cut_off and meld.kind == "samba":
            seen = [RUN_ORDER.index(c.rank.value) for c in cards if c.rank.value in RUN_ORDER]
            low_opts = RUN_ORDER[: min(seen) + 1] if seen else RUN_ORDER
            high_opts = RUN_ORDER[max(seen) :] if seen else RUN_ORDER

            def end(suffix: str, kind: QuestionKind, which: str, options: list[str]) -> str | None:
                value = self.ask(
                    Question(
                        id=f"{ref}.{suffix}",
                        kind=kind,
                        team=owner,
                        target=ref,
                        prompt=f"Part of {label} is out of view. What's its {which} card?",
                        input="choice",
                        options=[QuestionOption(value=r, label=r) for r in options],
                    )
                )
                return value if isinstance(value, str) else None

            low = end("low", "samba_low", "lowest", low_opts)
            high = end("high", "samba_high", "highest", high_opts)
            if low is not None and high is not None and RUN_ORDER.index(low) <= RUN_ORDER.index(high):
                run_ranks = [Rank(r) for r in RUN_ORDER[RUN_ORDER.index(low) : RUN_ORDER.index(high) + 1]]
                naturals, jokers, twos = len(run_ranks), 0, 0
            else:
                naturals = None

        counts_known = None not in (naturals, jokers, twos)
        return ResolvedMeld(
            ref=ref,
            kind=meld.kind,
            rank=meld.rank,
            suit=meld.suit,
            cards=cards,
            cut_off=meld.cut_off,
            run_ranks=run_ranks,
            card_count=naturals + jokers + twos if counts_known else None,  # type: ignore[operator]
            naturals=naturals,
            jokers=jokers,
            twos=twos,
            resolved=all(q.answer is not None for q in self.questions[before:]),
        )


def _suit_choice() -> dict:
    return {
        "input": "choice",
        "options": [QuestionOption(value=s.value, label=f"{SUIT_SYMBOL[s]} {s.value}") for s in Suit],
    }


def _meld_label(team: str, meld: Meld) -> str:
    if meld.kind == "canasta" and meld.rank:
        return f"{team}'s {meld.rank.value}s canasta"
    if meld.kind == "samba" and meld.suit:
        return f"{team}'s {SUIT_SYMBOL[meld.suit]} samba"
    if meld.kind == "wild_canasta":
        return f"{team}'s wild canasta"
    return f"{team}'s {meld.kind.replace('_', ' ')} meld"


def _build(
    reading: BoardReading, names: dict[str, str], answers: dict[str, AnswerValue]
) -> tuple[list[Question], ResolvedBoard]:
    b = _Builder(reading, names, answers)
    sources: list[tuple[TeamKey, str, TeamCards]] = [("A", "A", reading.team_a), ("B", "B", reading.team_b)]

    pending = 0
    for i, cluster in enumerate(reading.unassigned):
        owner = b.ask(
            Question(
                id=f"U{i}.team",
                kind="unassigned_owner",
                target=f"U{i}",
                prompt=f"Whose cards are these: {cluster.location}?",
                input="choice",
                options=[QuestionOption(value=k, label=names[k]) for k in ("A", "B")],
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
        has_red_pile[owner] |= cards.red_three_pile is not None
        for j, meld in enumerate(cards.open_melds):
            teams[owner].open_melds.append(b.meld(prefix, j, owner, meld))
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
                prompt=prompt,
                input="number",
                min=1 if has_red_pile[key] else 0,
                max=MAX_RED_THREES,
                default=None if has_red_pile[key] else 0,
            )
        )

    board = ResolvedBoard(teams=list(teams.values()), unassigned_pending=pending, complete=b.remaining == 0)
    return b.questions, board


def build_questions(reading: BoardReading, names: dict[str, str], answers: dict[str, AnswerValue]) -> QuestionSet:
    questions, board = _build(reading, names, answers)
    return QuestionSet(questions=questions, remaining=sum(q.answer is None for q in questions), board=board)


def _check(board: ResolvedBoard) -> None:
    for team in board.teams:
        for pile in team.scoring_piles:
            if pile.category == "dirty" and pile.jokers is not None and pile.twos is not None:
                if not 1 <= pile.jokers + pile.twos <= MAX_DIRTY_WILDS:
                    raise AppError(
                        422,
                        "invalid_answer",
                        f"A dirty canasta has 1 to {MAX_DIRTY_WILDS} wild cards (jokers plus 2s).",
                        {"question": f"{pile.ref}.jokers"},
                    )


def apply_answers(
    reading: BoardReading,
    names: dict[str, str],
    current: dict[str, AnswerValue],
    updates: dict[str, AnswerValue | None],
) -> dict[str, AnswerValue]:
    """Validate `updates` (None clears an answer) and return the new answer set."""
    kept = _apply_answers(lambda a: _build(reading, names, a), current, updates, _check)
    return _keep_corrections(reading, names, current, kept)


def correct_piles(
    reading: BoardReading,
    names: dict[str, str],
    current: dict[str, AnswerValue],
    kinds: dict[str, str],
) -> dict[str, AnswerValue]:
    """Set the kind of scoring piles by ref ({"A.p0": "clean"}), e.g. from the summary on the
    table screen. Answers that stop applying (a dirty pile's joker count after it's changed
    to clean) are dropped."""
    refs = {p.ref for t in _build(reading, names, current)[1].teams for p in t.scoring_piles}
    merged = dict(current)
    for ref, kind in kinds.items():
        if ref not in refs:
            raise AppError(422, "unknown_pile", f"There's no scoring pile {ref!r} on this board.", {"pile": ref})
        if kind not in PILE_KINDS:
            raise AppError(422, "invalid_answer", "Pick one of: " + ", ".join(PILE_KINDS) + ".", {"pile": ref})
        merged[f"{ref}.category"] = kind
    kept = _apply_answers(lambda a: _build(reading, names, a), merged, {}, _check)
    return _keep_corrections(reading, names, merged, kept)


def _keep_corrections(
    reading: BoardReading, names: dict[str, str], before: dict[str, AnswerValue], kept: dict[str, AnswerValue]
) -> dict[str, AnswerValue]:
    """Pile corrections aren't questions, so the stale-answer pruning would drop them; keep
    the ones that still point at a pile."""
    refs = {p.ref for t in _build(reading, names, kept)[1].teams for p in t.scoring_piles}
    for key, value in before.items():
        if key.endswith(".category") and key.removesuffix(".category") in refs:
            kept.setdefault(key, value)
    return kept
