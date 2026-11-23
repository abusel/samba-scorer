"""Round scoring. Expected totals are worked out by hand from the house rules."""

import pytest

from app.cards import Rank
from app.services.board_questions import ResolvedBoard, ResolvedMeld, ResolvedPile, ResolvedTeam
from app.services.hand_questions import ResolvedCard, ResolvedHand
from app.services.scoring import Adjustment, PerfectCut, RoundInputs, ScoredHand, card_value, score_round
from tests.conftest import fake_response, png_bytes
from tests.test_identify_board import merged_reading, start_scan
from tests.test_identify_hand import hand_output


def rc(code: str) -> ResolvedCard:
    from app.cards import parse_card_code

    c = parse_card_code(code, allow_unknown_suit=True)
    return ResolvedCard(rank=c.rank, suit=c.suit, answered=False)


def pile(category, *, rank=None, suit=None, run=None, naturals=None, jokers=None, twos=None, ref="A.p0"):
    return ResolvedPile(
        ref=ref, category=category, top_card=None, rank=rank, suit=suit, run=run,
        naturals=naturals, jokers=jokers, twos=twos, resolved=True,
    )  # fmt: skip


def meld(kind, codes, *, rank=None, suit=None, cut_off=False, naturals=None, jokers=None, twos=None, run_ranks=None):
    cards = [rc(c) for c in codes]
    return ResolvedMeld(
        ref="A.m0", kind=kind, rank=rank, suit=suit, cards=cards, cut_off=cut_off, run_ranks=run_ranks,
        card_count=len(cards), naturals=naturals, jokers=jokers, twos=twos, resolved=True,
    )  # fmt: skip


def team(key, name, piles=(), melds=(), red_threes=0):
    return ResolvedTeam(key=key, name=name, open_melds=list(melds), scoring_piles=list(piles), red_threes=red_threes)


def board(a: ResolvedTeam, b: ResolvedTeam, *, complete=True, pending=0) -> ResolvedBoard:
    return ResolvedBoard(teams=[a, b], unassigned_pending=pending, complete=complete)


def hand(team_key, label, codes, complete=True) -> ScoredHand:
    cards = [rc(c) for c in codes]
    return ScoredHand(
        team=team_key, label=label, hand=ResolvedHand(cards=cards, card_count=len(cards), complete=complete)
    )


@pytest.mark.parametrize(
    ("rank", "value"),
    [("JOKER", 50), ("2", 20), ("A", 20), ("K", 10), ("8", 10), ("7", 5), ("4", 5)],
)
def test_card_values(rank, value):
    assert card_value(Rank(rank)) == value


def test_full_round():
    us = team(
        "A",
        "Us",
        piles=[
            pile("clean", rank="Q", naturals=7, jokers=0, twos=0),  # 500 + 70
            pile("dirty", rank="5", naturals=5, jokers=1, twos=1),  # 300 + 25 + 50 + 20
            pile("samba", suit="hearts", run="8-A"),  # 2000 + 6x10 + 20
            pile("sevens", rank="7", naturals=7, jokers=0, twos=0),  # 2000 + 35
            pile("wild", naturals=0, jokers=2, twos=5),  # 2000 + 100 + 100
        ],
        melds=[meld("canasta", ["6D", "6C", "2H"], rank="6")],  # 5 + 5 + 20
        red_threes=2,  # 200
    )
    them = team("B", "Them", melds=[meld("samba", ["6H", "7H", "8H", "9H", "10H"], suit="hearts")])  # 40
    hands = [
        hand("A", "Sam", ["KS", "3H", "3C", "JOKER"]),  # -(10 + 100 + 5 + 50)
        hand("B", "Lee", ["AS", "2D"]),  # -(20 + 20)
    ]
    inputs = RoundInputs(
        went_out="A",
        perfect_cuts=[PerfectCut(team="A", player="Sam")],
        adjustments=[Adjustment(team="A", points=50, note="Foot left unopened")],
    )
    result = score_round(board(us, them), hands, inputs)

    a, b = result.teams
    assert (a.bonus_points, a.table_points, a.rack_points, a.adjustment_points) == (9100, 510, -165, 50)
    assert a.total == 9495
    assert (b.bonus_points, b.table_points, b.rack_points, b.total) == (0, 40, -40, 0)
    assert result.complete and result.missing == []
    assert a.closed == {"clean": 1, "dirty": 1, "samba": 1, "sevens": 1, "wild": 1}
    # Going out needs five clean canastas.
    assert a.can_go_out is False
    assert result.warnings == ["Us is marked as going out but hasn't closed 4 more clean canastas."]
    labels = [line.label for line in a.lines]
    assert "Closed clean canasta (Qs)" in labels and "Went out" in labels and "Foot left unopened" in labels
    assert "Perfect cut (Sam)" in labels


def test_can_go_out_with_the_required_piles():
    piles = [pile("clean", rank="K", naturals=7, jokers=0, twos=0) for _ in range(5)] + [
        pile("dirty", rank="9", naturals=5, jokers=0, twos=2),
        pile("sevens", rank="7", naturals=7, jokers=0, twos=0),
        pile("wild", naturals=0, jokers=0, twos=7),
        pile("samba", suit="clubs", run="4-10"),
    ]
    result = score_round(board(team("A", "Us", piles), team("B", "Them")), [], RoundInputs(went_out="A"))
    assert result.teams[0].can_go_out and result.warnings == []
    # 5x500 + 300 + 2000 + 2000 + 2000 + going out 2000
    assert result.teams[0].bonus_points == 10800


def test_super_samba_round_without_a_super_samba_voids_samba_bonuses():
    us = team("A", "Us", [pile("samba", suit="spades", run="4-10")])  # 4..7 = 20, 8,9,10 = 30
    result = score_round(board(us, team("B", "Them")), [], RoundInputs(super_samba_round=True))
    a = result.teams[0]
    assert a.bonus_points == 0 and a.table_points == 50
    assert "no super samba closed" in a.lines[0].label


def test_super_samba_round_with_a_super_samba():
    us = team(
        "A", "Us", [pile("samba", suit="spades", run="super"), pile("samba", suit="clubs", run="8-A", ref="A.p1")]
    )
    result = score_round(board(us, team("B", "Them")), [], RoundInputs(super_samba_round=True))
    a = result.teams[0]
    # 3000 + 2000 bonus; super samba 4..A = 4x5 + 6x10 + 20 = 100, 8..A = 80
    assert (a.bonus_points, a.table_points) == (5000, 180)
    assert a.closed == {"super_samba": 1, "samba": 1}


def test_super_samba_outside_a_super_round_scores_as_samba_with_warning():
    us = team("A", "Us", [pile("samba", suit="spades", run="super")])
    result = score_round(board(us, team("B", "Them")), [], RoundInputs())
    assert result.teams[0].bonus_points == 2000
    assert "outside a super-samba round" in result.warnings[0]


def test_cut_off_melds_use_answered_totals():
    us = team(
        "A",
        "Us",
        melds=[
            meld("canasta", ["5S", "5C", "2C"], rank="5", cut_off=True, naturals=5, jokers=1, twos=1),  # 25+50+20
            meld(
                "samba", ["6H", "7H"], suit="hearts", cut_off=True, run_ranks=[Rank(r) for r in "56789"]
            ),  # 5,6,7 = 15; 8,9 = 20
        ],
    )
    result = score_round(board(us, team("B", "Them")), [], RoundInputs())
    assert result.teams[0].table_points == 95 + 35 and result.complete


def test_unknowns_are_listed_and_counted_as_zero():
    us = team(
        "A",
        "Us",
        piles=[
            pile("dirty", rank="8", naturals=None, jokers=None, twos=None),
            pile("unknown"),
        ],
        melds=[meld("canasta", ["9S", "9C"], rank="9", cut_off=True)],
        red_threes=None,
    )
    hands = [hand("A", "Sam", ["3"], complete=False)]
    result = score_round(board(us, team("B", "Them"), complete=False, pending=1), hands, RoundInputs())
    a = result.teams[0]
    assert a.bonus_points == 300  # the dirty canasta's bonus is known even if its cards aren't
    assert a.table_points == 0 and a.rack_points == 0
    assert result.complete is False
    assert result.missing == [
        "There are unanswered questions about the table.",
        "1 group(s) of cards on the table haven't been assigned to a team.",
        "Us: the cards in the dirty canasta pile (8s)",
        "Us: what kind of pile one scoring pile is",
        "Us: the cards in open 9s canasta",
        "Us: how many red 3s",
        "Us: the color of a 3 in Sam's rack",
        "Us: unanswered questions about Sam's rack",
    ]


# ---- API ----


async def _board_and_hand(client, headers, fake_llm, *, hand_team="A"):
    fake_llm.response = fake_response(merged_reading())
    board_id = (await start_scan(client, headers, team_a_name="Us", team_b_name="Them")).json()["scan_id"]
    fake_llm.response = fake_response(hand_output(["KS", "3H"]))
    data = {"player_name": "Sam", **({"team": hand_team} if hand_team else {})}
    r = await client.post(
        "/api/v1/hands", files={"image": ("r.png", png_bytes(), "image/png")}, data=data, headers=headers
    )
    return board_id, r.json()["scan_id"]


async def test_score_round_trip(client, auth_headers, fake_llm):
    board_id, hand_id = await _board_and_hand(client, auth_headers, fake_llm)
    calls = len(fake_llm.calls)

    r = await client.post(
        "/api/v1/scores",
        json={"board_scan_id": board_id, "hands": [{"scan_id": hand_id}], "round": {"went_out": "B"}},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["complete"] is False and first["missing"]
    assert first["hands"] == [{"scan_id": hand_id, "team": "A", "player_name": "Sam"}]

    # Answer the board's questions: dirty 5s = 1 joker + 1 two, samba 8-A, 2 red 3s for Us.
    answers = {"A.p0.jokers": 1, "A.p0.twos": 1, "A.p1.run": "8-A", "A.red_threes": 2, "B.red_threes": 0}
    r = await client.post(f"/api/v1/boards/{board_id}/answers", json={"answers": answers}, headers=auth_headers)
    assert r.status_code == 200, r.text

    r = await client.patch(
        f"/api/v1/scores/{first['score_id']}",
        json={"round": {"went_out": "B", "adjustments": [{"team": "A", "points": 25, "note": "Foot"}]}},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    us, them = body["teams"]
    # Us: bonuses 300 + 2000 + 500 + 200 red 3s; table 6s 30 + 2s 60 + dirty 95 + samba 80 + clean 70;
    #     rack KS + red 3 = -110; adjustment +25
    assert (us["bonus_points"], us["table_points"], us["rack_points"], us["adjustment_points"]) == (3000, 335, -110, 25)
    assert us["total"] == 3250
    # Them: went out 2000; table kings 100 + samba 40
    assert (them["bonus_points"], them["table_points"], them["total"]) == (2000, 140, 2140)
    assert body["complete"] is True and body["missing"] == []
    assert body["warnings"] == [
        "Them is marked as going out but hasn't closed 5 more clean canastas, 1 more dirty canasta, "
        "1 more 7s canasta, 1 more wild canasta, 1 more samba."
    ]
    assert len(fake_llm.calls) == calls  # scoring never calls the model

    assert (await client.get(f"/api/v1/scores/{first['score_id']}", headers=auth_headers)).json() == body


async def test_score_validation(client, auth_headers, fake_llm):
    board_id, hand_id = await _board_and_hand(client, auth_headers, fake_llm, hand_team=None)
    url = "/api/v1/scores"

    r = await client.post(url, json={"board_scan_id": board_id, "hands": [{"scan_id": hand_id}]}, headers=auth_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "hand_team_required"

    dup = [{"scan_id": hand_id, "team": "A"}, {"scan_id": hand_id, "team": "A"}]
    r = await client.post(url, json={"board_scan_id": board_id, "hands": dup}, headers=auth_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "duplicate_hand"

    # A hand scan id where the board should be.
    r = await client.post(url, json={"board_scan_id": hand_id}, headers=auth_headers)
    assert r.status_code == 404 and r.json()["error"]["code"] == "scan_not_found"

    bad_adj = {"board_scan_id": board_id, "round": {"adjustments": [{"team": "A", "points": 10, "note": ""}]}}
    assert (await client.post(url, json=bad_adj, headers=auth_headers)).status_code == 422


async def test_scores_are_private(client, auth_headers, fake_llm):
    from tests.conftest import register

    board_id, _ = await _board_and_hand(client, auth_headers, fake_llm)
    score_id = (await client.post("/api/v1/scores", json={"board_scan_id": board_id}, headers=auth_headers)).json()[
        "score_id"
    ]
    other = await register(client, "other@example.com")
    assert (await client.get(f"/api/v1/scores/{score_id}", headers=other)).status_code == 404
    r = await client.post("/api/v1/scores", json={"board_scan_id": board_id}, headers=other)
    assert r.status_code == 404


def test_several_perfect_cuts_in_one_round():
    cuts = [PerfectCut(team="A", player="Sam"), PerfectCut(team="A", player="Kim"), PerfectCut(team="B")]
    result = score_round(board(team("A", "Us"), team("B", "Them")), [], RoundInputs(perfect_cuts=cuts))
    assert [t.bonus_points for t in result.teams] == [200, 100]


def test_cut_off_meld_of_unclear_kind_counts_visible_cards_with_warning():
    us = team("A", "Us", melds=[meld("unclear", ["JS", "AS"], cut_off=True)])
    result = score_round(board(us, team("B", "Them")), [], RoundInputs())
    a = result.teams[0]
    assert a.table_points == 30 and result.complete
    assert a.lines[0].label == "Cards in open unclear meld (visible cards only)"
    assert "only its visible cards were counted" in result.warnings[0]
