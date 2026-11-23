"""Questions the model asks about specific cards (hands and open melds), plus cut-off meld totals."""

import pytest

from app.errors import AppError
from app.llm.card_schema import CardQuestion, LlmCardQuestionFields, ReadCard
from app.llm.identify_board import BoardReading, Meld, MeldCardQuestion, TeamCards, UnassignedCards
from app.llm.identify_hand import HandReading
from app.services.board_questions import apply_answers, build_questions
from app.services.hand_questions import apply_hand_answers, build_hand_questions
from app.services.questions import parse_card_code
from tests.conftest import fake_response
from tests.test_identify_board import first_photo_reading, start_scan
from tests.test_identify_hand import hand_output

NAMES = {"A": "Us", "B": "Them"}


def rc(rank: str, suit: str | None = None, confidence: str = "high") -> ReadCard:
    return ReadCard(rank=rank, suit=suit, confidence=confidence)


def hand(cards, questions=()) -> HandReading:
    return HandReading(
        outcome="identified", cards=list(cards), complete=True, photo_requests=[], questions=list(questions), notes=None
    )


def which(i, *cands, reason="Partly covered by the joker.") -> CardQuestion:
    from app.cards import Card

    return CardQuestion(
        kind="which_card", card_index=i, candidates=[Card(rank=r, suit=s) for r, s in cands], reason=reason
    )


def how_many(i, reason="Stacked exactly on top of each other.") -> CardQuestion:
    return CardQuestion(kind="how_many", card_index=i, candidates=[], reason=reason)


# ---- card codes ----


@pytest.mark.parametrize(
    ("code", "expected"),
    [("10H", ("10", "hearts")), ("ks", ("K", "spades")), ("JOKER", ("JOKER", None)), ("2C", ("2", "clubs"))],
)
def test_parse_card_code(code, expected):
    c = parse_card_code(code)
    assert (c.rank.value, c.suit.value if c.suit else None) == expected


@pytest.mark.parametrize("code", ["", "H", "11H", "KX", "JOKERH", "10"])
def test_parse_card_code_rejects(code):
    assert parse_card_code(code) is None


# ---- hands ----


def test_which_card_question_patches_the_hand():
    reading = hand([rc("K", "spades"), rc("8", "diamonds", "low")], [which(1, ("8", "diamonds"), ("6", "diamonds"))])
    qset = build_hand_questions(reading, {})
    [q] = qset.questions
    assert q.id == "c1.card" and q.input == "card" and q.default == "8D"
    assert [o.value for o in q.options] == ["8D", "6D"] and [o.label for o in q.options] == ["8♦", "6♦"]
    assert q.prompt == "Which card is card 2 from the left? We read it as the 8♦."
    assert q.reason == "Partly covered by the joker."
    assert not qset.hand.complete

    # Any card is accepted, not just the suggestions.
    answers = apply_hand_answers(reading, {}, {"c1.card": "9H"})
    resolved = build_hand_questions(reading, answers).hand
    assert [(c.rank, c.suit, c.answered) for c in resolved.cards] == [("K", "spades", False), ("9", "hearts", True)]
    assert resolved.complete


def test_how_many_question_repeats_the_card():
    reading = hand([rc("7", "hearts"), rc("Q", "clubs")], [how_many(0)])
    q = build_hand_questions(reading, {}).questions[0]
    assert (q.id, q.min, q.max, q.default) == ("c0.count", 1, 6, 1)
    answers = apply_hand_answers(reading, {}, {"c0.count": 3})
    resolved = build_hand_questions(reading, answers).hand
    assert resolved.card_count == 4 and [c.rank for c in resolved.cards] == ["7", "7", "7", "Q"]


def test_unsure_card_without_a_model_question_keeps_its_reading():
    qset = build_hand_questions(hand([rc("5", "clubs", "low")]), {})
    assert qset.questions == [] and qset.hand.complete
    assert qset.hand.cards[0].rank == "5"


def test_unsure_three_is_asked_because_colour_changes_the_score():
    [q] = build_hand_questions(hand([rc("3", "diamonds", "low")]), {}).questions
    assert q.kind == "which_card" and [o.value for o in q.options] == ["3D", "3H", "3C"]
    assert "red 3" in q.reason


def test_which_card_questions_that_cannot_change_the_score_are_dropped():
    same_value = which(0, ("A", "diamonds"), ("A", "hearts"))
    assert build_hand_questions(hand([rc("A", "diamonds", "low")], [same_value]), {}).questions == []
    # A 3's colour matters in a rack, so the same shape of question is kept there.
    red_or_black = which(0, ("3", "hearts"), ("3", "spades"))
    assert len(build_hand_questions(hand([rc("3", "hearts", "low")], [red_or_black]), {}).questions) == 1


@pytest.mark.parametrize(
    ("updates", "code"), [({"c0.card": "ZZ"}, "invalid_answer"), ({"c9.card": "KS"}, "unknown_question")]
)
def test_hand_answer_errors(updates, code):
    reading = hand([rc("5", "clubs", "low")], [which(0, ("5", "clubs"), ("K", "clubs"))])
    with pytest.raises(AppError) as e:
        apply_hand_answers(reading, {}, updates)
    assert e.value.code == code


async def test_hand_questions_api(client, auth_headers, fake_llm):
    q = LlmCardQuestionFields(
        kind="which_card",
        card_index=1,
        candidates=["8D", "6D"],
        reason="Covered by the joker.",
    )
    fake_llm.response = fake_response(hand_output(["KS", "8D"], unsure=[1], questions=[q]))
    scan_id = (
        await client.post("/api/v1/hands", files={"image": ("r.png", _png(), "image/png")}, headers=auth_headers)
    ).json()["scan_id"]

    body = (await client.get(f"/api/v1/hands/{scan_id}/questions", headers=auth_headers)).json()
    assert [q["id"] for q in body["questions"]] == ["c1.card"] and body["remaining"] == 1

    r = await client.post(f"/api/v1/hands/{scan_id}/answers", json={"answers": {"c1.card": "6D"}}, headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["remaining"] == 0 and body["hand"]["complete"]
    assert body["hand"]["cards"][1] == {"rank": "6", "suit": "diamonds", "answered": True}
    assert (await client.get(f"/api/v1/hands/{scan_id}", headers=auth_headers)).json()["questions_remaining"] == 0


def _png():
    from tests.conftest import png_bytes

    return png_bytes()


# ---- open melds ----


def board(a_melds=(), b_melds=(), questions=(), unassigned=()) -> BoardReading:
    return BoardReading(
        outcome="identified",
        team_a=TeamCards(open_melds=list(a_melds)),
        team_b=TeamCards(open_melds=list(b_melds)),
        unassigned=list(unassigned),
        complete=True,
        photo_requests=[],
        questions=list(questions),
        notes=None,
    )


def m(kind, cards, *, rank=None, suit=None, cut_off=False) -> Meld:
    return Meld(kind=kind, rank=rank, suit=suit, cards=list(cards), cut_off=cut_off, photos=[1])


def meld_q(owner, mi, q: CardQuestion) -> MeldCardQuestion:
    return MeldCardQuestion(**q.model_dump(), owner=owner, meld_index=mi)


def non_red_three_ids(qset) -> list[str]:
    return [q.id for q in qset.questions if q.kind != "red_three_count"]


def test_meld_card_questions_patch_the_meld():
    kings = m("canasta", [rc("JOKER"), rc("K", "clubs"), rc("K", "spades", "low")], rank="K")
    # K♠ or K♣ scores the same, so that question isn't asked; K or 7 is.
    reading = board(b_melds=[kings], questions=[meld_q("B", 0, which(2, ("K", "spades"), ("K", "clubs")))])
    assert non_red_three_ids(build_questions(reading, NAMES, {})) == []
    reading = board(b_melds=[kings], questions=[meld_q("B", 0, which(2, ("K", "spades"), ("7", "spades")))])
    qset = build_questions(reading, NAMES, {})
    assert non_red_three_ids(qset) == ["B.m0.c2.card"]
    q = qset.questions[0]
    assert q.team == "B" and q.target == "B.m0.c2"
    assert q.prompt == "Which card is card 3 in Them's Ks canasta? We read it as the K♠."

    answers = apply_answers(reading, NAMES, {}, {"B.m0.c2.card": "KC"})  # any card is accepted
    resolved = build_questions(reading, NAMES, answers).board.teams[1].open_melds[0]
    assert [c.suit for c in resolved.cards] == [None, "clubs", "clubs"]
    assert (resolved.naturals, resolved.jokers, resolved.twos, resolved.card_count) == (2, 1, 0, 3)
    assert resolved.resolved


def test_meld_how_many_counts_stacked_duplicates():
    eights = m("canasta", [rc("8", "hearts"), rc("8", "spades")], rank="8")
    reading = board(a_melds=[eights], questions=[meld_q("A", 0, how_many(1))])
    answers = apply_answers(reading, NAMES, {}, {"A.m0.c1.count": 3})
    resolved = build_questions(reading, NAMES, answers).board.teams[0].open_melds[0]
    assert resolved.card_count == 4 and resolved.naturals == 4


def test_clear_open_melds_ask_nothing():
    sixes = m("canasta", [rc("6", "clubs"), rc("6", "diamonds"), rc("2", "hearts")], rank="6")
    qset = build_questions(board(a_melds=[sixes]), NAMES, {})
    assert non_red_three_ids(qset) == []
    resolved = qset.board.teams[0].open_melds[0]
    assert (resolved.naturals, resolved.twos, resolved.resolved) == (2, 1, True)


def test_cut_off_canasta_asks_totals_at_least_what_is_seen():
    fives = m("canasta", [rc("5", "spades"), rc("5", "clubs"), rc("2", "clubs")], rank="5", cut_off=True)
    reading = board(a_melds=[fives])
    qset = build_questions(reading, NAMES, {})
    # A canasta on the table has no hidden wilds (house rule): only its 5s are asked.
    assert non_red_three_ids(qset) == ["A.m0.naturals"]
    nat = qset.questions[0]
    assert nat.prompt == "Part of Us's 5s canasta is out of view. How many 5s are in it in total?"
    assert (nat.min, nat.default) == (2, 2)
    assert qset.board.teams[0].open_melds[0].card_count is None

    with pytest.raises(AppError):
        apply_answers(reading, NAMES, {}, {"A.m0.naturals": 1})  # fewer than we can see
    answers = apply_answers(reading, NAMES, {}, {"A.m0.naturals": 6})
    resolved = build_questions(reading, NAMES, answers).board.teams[0].open_melds[0]
    # 6 fives + the one visible 2; no hidden wilds
    assert (resolved.naturals, resolved.jokers, resolved.twos, resolved.card_count, resolved.resolved) == (
        6,
        0,
        1,
        7,
        True,
    )


def test_cut_off_samba_asks_its_ends():
    run = m("samba", [rc("6", "hearts"), rc("7", "hearts"), rc("8", "hearts")], suit="hearts", cut_off=True)
    reading = board(a_melds=[run])
    qset = build_questions(reading, NAMES, {})
    low, high = qset.questions[:2]
    assert (low.id, high.id) == ("A.m0.low", "A.m0.high")
    assert [o.value for o in low.options] == ["4", "5", "6"]
    assert [o.value for o in high.options] == ["8", "9", "10", "J", "Q", "K", "A"]
    assert low.prompt == "Part of Us's ♥ samba is out of view. What's its lowest card?"

    answers = apply_answers(reading, NAMES, {}, {"A.m0.low": "5", "A.m0.high": "10"})
    assert build_questions(reading, NAMES, answers).board.teams[0].open_melds[0].card_count == 6


def test_unassigned_meld_questions_wait_for_the_team():
    cluster = UnassignedCards(
        location="Bottom-left corner", open_melds=[m("canasta", [rc("Q", "clubs", "low")], rank="Q")]
    )
    reading = board(unassigned=[cluster], questions=[meld_q("U0", 0, which(0, ("Q", "clubs"), ("7", "clubs")))])
    assert non_red_three_ids(build_questions(reading, NAMES, {})) == ["U0.team"]
    answers = apply_answers(reading, NAMES, {}, {"U0.team": "A"})
    qset = build_questions(reading, NAMES, answers)
    assert non_red_three_ids(qset) == ["U0.team", "U0.m0.c0.card"]
    assert "Us's Qs canasta" in qset.questions[1].prompt


async def test_board_scan_reports_questions_remaining(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(first_photo_reading())
    body = (await start_scan(client, auth_headers)).json()
    # first_photo_reading: Us has a dirty pile + an unknown pile (both cut off) and a red-three pile.
    assert body["questions_remaining"] == len(
        (await client.get(f"/api/v1/boards/{body['scan_id']}/questions", headers=auth_headers)).json()["questions"]
    )


def test_suitless_card_answer_is_accepted():
    # The model read a jack but not its suit; its own suggestion ("J") must be a valid answer.
    from app.cards import Card

    j_or_7 = CardQuestion(kind="which_card", card_index=0, candidates=[Card(rank="J"), Card(rank="7")], reason="r")
    reading = hand([rc("J", None, "low")], [j_or_7])
    q = build_hand_questions(reading, {}).questions[0]
    assert q.default == "J"
    answers = apply_hand_answers(reading, {}, {"c0.card": q.default})
    [card] = build_hand_questions(reading, answers).hand.cards
    assert (card.rank, card.suit, card.answered) == ("J", None, True)
