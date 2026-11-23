import pytest

from app.errors import AppError
from app.llm.card_schema import ReadCard
from app.llm.identify_board import BoardReading, Pile, RedThreePile, TeamCards, UnassignedCards
from app.services.board_questions import apply_answers, build_questions
from tests.conftest import fake_response, png_bytes
from tests.test_identify_board import merged_reading, start_scan

NAMES = {"A": "Us", "B": "Them"}


def top(rank: str, suit: str | None = None) -> ReadCard:
    return ReadCard(rank=rank, suit=suit, confidence="high")


def pile(category: str, top_card: ReadCard | None = None) -> Pile:
    return Pile(category=category, top_card=top_card, cut_off=False, photos=[1])


def board(a_piles=(), b_piles=(), *, a_red=False, b_red=False, unassigned=()) -> BoardReading:
    red = RedThreePile(cut_off=False, photos=[1])
    return BoardReading(
        outcome="identified",
        team_a=TeamCards(scoring_piles=list(a_piles), red_three_pile=red if a_red else None),
        team_b=TeamCards(scoring_piles=list(b_piles), red_three_pile=red if b_red else None),
        unassigned=list(unassigned),
        complete=True,
        photo_requests=[],
        notes=None,
    )


def ids(qset) -> list[str]:
    return [q.id for q in qset.questions]


def test_known_piles_ask_nothing_beyond_red_threes():
    reading = board([pile("sevens", top("7", "clubs")), pile("clean", top("Q", "spades"))])
    qset = build_questions(reading, NAMES, {})
    assert ids(qset) == ["A.red_threes", "B.red_threes"]
    sevens, clean = qset.board.teams[0].scoring_piles
    assert (sevens.rank, sevens.naturals, sevens.resolved) == ("7", 7, True)
    assert (clean.rank, clean.naturals, clean.jokers, clean.twos, clean.resolved) == ("Q", 7, 0, 0, True)


def test_red_three_questions_depend_on_whether_a_pile_was_seen():
    qset = build_questions(board(a_red=True), NAMES, {})
    a, b = qset.questions
    assert (a.prompt, a.min, a.default) == ("How many red 3s are in Us's red-three pile?", 1, None)
    assert (b.min, b.default) == (0, 0)
    assert "didn't see a red-three pile" in b.prompt


def test_dirty_pile_asks_jokers_and_twos_and_derives_naturals():
    reading = board([pile("dirty", top("5", "spades"))])
    qset = build_questions(reading, NAMES, {})
    assert ids(qset)[:2] == ["A.p0.jokers", "A.p0.twos"]
    assert qset.questions[0].prompt == "How many jokers are in Us's dirty canasta pile with the 5♠ on top?"
    assert qset.questions[0].max == 3

    answers = apply_answers(reading, NAMES, {}, {"A.p0.jokers": 1, "A.p0.twos": 1})
    p = build_questions(reading, NAMES, answers).board.teams[0].scoring_piles[0]
    assert (p.rank, p.naturals, p.jokers, p.twos, p.resolved) == ("5", 5, 1, 1, True)


def test_dirty_pile_needs_at_least_one_wild_and_at_most_three():
    reading = board([pile("dirty", top("5", "spades"))])
    with pytest.raises(AppError) as e:
        apply_answers(reading, NAMES, {}, {"A.p0.jokers": 0, "A.p0.twos": 0})
    assert e.value.code == "invalid_answer"
    with pytest.raises(AppError):
        apply_answers(reading, NAMES, {}, {"A.p0.jokers": 2, "A.p0.twos": 2})


def test_dirty_pile_with_wild_on_top_asks_rank():
    qset = build_questions(board([pile("dirty", top("JOKER"))]), NAMES, {})
    assert ids(qset)[0] == "A.p0.rank"
    assert "joker on top" in qset.questions[0].prompt


def test_wild_pile_asks_jokers_and_derives_twos():
    reading = board([pile("wild", top("2", "hearts"))])
    answers = apply_answers(reading, NAMES, {}, {"A.p0.jokers": 3})
    p = build_questions(reading, NAMES, answers).board.teams[0].scoring_piles[0]
    assert (p.jokers, p.twos, p.naturals, p.card_count) == (3, 4, 0, 7)


def test_samba_pile_asks_run_and_super_samba_has_eleven_cards():
    reading = board([pile("samba", top("9", "diamonds"))])
    qset = build_questions(reading, NAMES, {})
    run_q = qset.questions[0]
    assert run_q.id == "A.p0.run"
    assert [o.value for o in run_q.options] == ["4-10", "5-J", "6-Q", "7-K", "8-A", "super"]

    answers = apply_answers(reading, NAMES, {}, {"A.p0.run": "super"})
    p = build_questions(reading, NAMES, answers).board.teams[0].scoring_piles[0]
    assert (p.suit, p.card_count, p.resolved) == ("diamonds", 11, True)


def test_samba_without_readable_top_asks_suit():
    assert ids(build_questions(board([pile("samba")]), NAMES, {}))[:2] == ["A.p0.suit", "A.p0.run"]


def test_unknown_pile_asks_kind_first_then_follow_ups():
    reading = board([pile("unknown", top("K", "hearts"))])
    assert ids(build_questions(reading, NAMES, {}))[0] == "A.p0.category"

    answers = apply_answers(reading, NAMES, {}, {"A.p0.category": "dirty"})
    assert ids(build_questions(reading, NAMES, answers))[:3] == ["A.p0.category", "A.p0.jokers", "A.p0.twos"]

    # Category and follow-ups can arrive together.
    answers = apply_answers(reading, NAMES, {}, {"A.p0.category": "wild", "A.p0.jokers": 7})
    assert build_questions(reading, NAMES, answers).board.teams[0].scoring_piles[0].twos == 0

    # Changing the kind drops answers that no longer apply.
    answers = apply_answers(reading, NAMES, answers, {"A.p0.category": "clean"})
    assert answers == {"A.p0.category": "clean"}


def test_unassigned_cluster_joins_the_chosen_team():
    cluster = UnassignedCards(location="Bottom-left corner", scoring_piles=[pile("dirty", top("8", "clubs"))])
    reading = board(unassigned=[cluster])
    qset = build_questions(reading, NAMES, {})
    assert ids(qset) == ["U0.team", "A.red_threes", "B.red_threes"]
    assert qset.questions[0].prompt == "Whose cards are these: Bottom-left corner?"
    assert qset.board.unassigned_pending == 1

    answers = apply_answers(reading, NAMES, {}, {"U0.team": "B"})
    qset = build_questions(reading, NAMES, answers)
    assert "U0.p0.jokers" in ids(qset)
    assert "Them's dirty canasta pile" in next(q for q in qset.questions if q.id == "U0.p0.jokers").prompt
    assert [p.ref for p in qset.board.teams[1].scoring_piles] == ["U0.p0"]
    assert qset.board.unassigned_pending == 0


@pytest.mark.parametrize(
    ("updates", "code"),
    [
        ({"A.p9.jokers": 1}, "unknown_question"),
        ({"A.red_threes": 13}, "invalid_answer"),
        ({"A.red_threes": "2"}, "invalid_answer"),
        ({"A.red_threes": True}, "invalid_answer"),
        ({"U0.team": "C"}, "unknown_question"),  # no unassigned clusters on this board
    ],
)
def test_rejects_bad_answers(updates, code):
    with pytest.raises(AppError) as e:
        apply_answers(board(), NAMES, {}, updates)
    assert e.value.code == code


def test_null_clears_an_answer_and_board_completes():
    reading = board([pile("clean", top("Q", "spades"))])
    answers = apply_answers(reading, NAMES, {}, {"A.red_threes": 2, "B.red_threes": 0})
    qset = build_questions(reading, NAMES, answers)
    assert qset.remaining == 0 and qset.board.complete
    assert [t.red_threes for t in qset.board.teams] == [2, 0]

    answers = apply_answers(reading, NAMES, answers, {"B.red_threes": None})
    assert build_questions(reading, NAMES, answers).remaining == 1


# ---- API ----


async def test_questions_api_round_trip(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(merged_reading())  # Us: dirty 5s, samba 9♦, clean Q♠; red-three pile
    scan_id = (await start_scan(client, auth_headers, team_a_name="Us", team_b_name="Them")).json()["scan_id"]
    calls_before = len(fake_llm.calls)

    r = await client.get(f"/api/v1/boards/{scan_id}/questions", headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert [q["id"] for q in body["questions"]] == [
        "A.p0.jokers",
        "A.p0.twos",
        "A.p1.run",
        "A.red_threes",
        "B.red_threes",
    ]
    assert body["remaining"] == 5 and body["board"]["complete"] is False

    answers = {"A.p0.jokers": 1, "A.p0.twos": 2, "A.p1.run": "6-Q", "A.red_threes": 3, "B.red_threes": 0}
    r = await client.post(f"/api/v1/boards/{scan_id}/answers", json={"answers": answers}, headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["remaining"] == 0 and body["board"]["complete"] is True
    us = body["board"]["teams"][0]
    assert [p["resolved"] for p in us["scoring_piles"]] == [True, True, True]
    assert us["scoring_piles"][0]["naturals"] == 4 and us["red_threes"] == 3

    # Persisted, and no LLM calls were made for any of this.
    again = (await client.get(f"/api/v1/boards/{scan_id}/questions", headers=auth_headers)).json()
    assert again == body
    assert len(fake_llm.calls) == calls_before


async def test_answers_api_errors(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(merged_reading())
    scan_id = (await start_scan(client, auth_headers)).json()["scan_id"]
    url = f"/api/v1/boards/{scan_id}/answers"

    r = await client.post(url, json={"answers": {"A.p0.jokers": 3, "A.p0.twos": 3}}, headers=auth_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_answer"
    r = await client.post(url, json={"answers": {"nope": 1}}, headers=auth_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_question"
    r = await client.post(url, json={"answers": {}}, headers=auth_headers)
    assert r.status_code == 422
    r = await client.get("/api/v1/boards/00000000-0000-0000-0000-000000000000/questions", headers=auth_headers)
    assert r.status_code == 404


async def test_adding_a_photo_resets_answers(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(merged_reading())
    scan_id = (await start_scan(client, auth_headers)).json()["scan_id"]
    await client.post(f"/api/v1/boards/{scan_id}/answers", json={"answers": {"A.red_threes": 2}}, headers=auth_headers)
    await client.post(
        f"/api/v1/boards/{scan_id}/photos",
        files={"image": ("t.png", png_bytes(), "image/png")},
        data={"taken_from_team": "B"},
        headers=auth_headers,
    )
    body = (await client.get(f"/api/v1/boards/{scan_id}/questions", headers=auth_headers)).json()
    assert all(q["answer"] is None for q in body["questions"])


# ---- correcting pile kinds ----


def test_correcting_a_pile_kind_drops_answers_that_no_longer_apply():
    from app.services.board_questions import correct_piles

    reading = board([pile("dirty", top("5", "spades")), pile("clean", top("Q", "hearts"))])
    answers = apply_answers(reading, NAMES, {}, {"A.p0.jokers": 1, "A.p0.twos": 1, "A.red_threes": 2})

    answers = correct_piles(reading, NAMES, answers, {"A.p0": "clean"})
    assert answers == {"A.red_threes": 2, "A.p0.category": "clean"}
    p0, p1 = build_questions(reading, NAMES, answers).board.teams[0].scoring_piles
    assert (p0.category, p0.corrected, p0.naturals) == ("clean", True, 7)
    assert (p1.category, p1.corrected) == ("clean", False)

    # Corrections survive later answers.
    answers = apply_answers(reading, NAMES, answers, {"B.red_threes": 0})
    assert answers["A.p0.category"] == "clean"


def test_correcting_an_unknown_pile_answers_its_question():
    from app.services.board_questions import correct_piles

    reading = board([pile("unknown", top("K", "hearts"))])
    answers = correct_piles(reading, NAMES, {}, {"A.p0": "clean"})
    qset = build_questions(reading, NAMES, answers)
    assert next(q for q in qset.questions if q.id == "A.p0.category").answer == "clean"


def test_correcting_a_missing_pile_is_rejected():
    from app.services.board_questions import correct_piles

    with pytest.raises(AppError) as e:
        correct_piles(board([pile("dirty", top("5", "spades"))]), NAMES, {}, {"A.p9": "clean"})
    assert e.value.code == "unknown_pile"


async def test_scoring_summary_and_corrections_api(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(merged_reading())  # Us: dirty 5S, samba 9D, clean QS; red-three pile
    body = (await start_scan(client, auth_headers, team_a_name="Us", team_b_name="Them")).json()
    us, them = body["scoring"]
    assert us["counts"] == {"sevens": 0, "wild": 0, "samba": 1, "clean": 1, "dirty": 1, "unknown": 0}
    assert us["red_three_pile"] is True and them["counts"]["clean"] == 0
    assert [(p["ref"], p["category"]) for p in us["piles"]] == [("A.p0", "dirty"), ("A.p1", "samba"), ("A.p2", "clean")]

    url = f"/api/v1/boards/{body['scan_id']}/piles"
    r = await client.put(url, json={"kinds": {"A.p0": "clean"}}, headers=auth_headers)
    assert r.status_code == 200, r.text
    us = r.json()["scoring"][0]
    assert us["counts"]["clean"] == 2 and us["counts"]["dirty"] == 0
    assert us["piles"][0]["corrected"] is True
    # The dirty pile's joker/2 questions are gone with it.
    qs = (await client.get(f"/api/v1/boards/{body['scan_id']}/questions", headers=auth_headers)).json()["questions"]
    assert not any(q["id"].startswith("A.p0.") for q in qs)

    assert (await client.put(url, json={"kinds": {"A.p0": "bogus"}}, headers=auth_headers)).status_code == 422
    r = await client.put(url, json={"kinds": {"B.p5": "clean"}}, headers=auth_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_pile"
