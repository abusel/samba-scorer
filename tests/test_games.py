from tests.conftest import fake_response, png_bytes, register
from tests.test_identify_board import merged_reading, start_scan
from tests.test_identify_hand import hand_output

BOARD_ANSWERS = {"A.p0.jokers": 1, "A.p0.twos": 1, "A.p1.run": "8-A", "A.red_threes": 2, "B.red_threes": 0}


def new_game(end=None, starting=(0, 500), dealer=0):
    return {
        "teams": [
            {"name": "Us", "starting_score": starting[0], "player_names": ["Ann", "Bob"]},
            {"name": "Them", "starting_score": starting[1], "player_names": ["Cy", "Di"]},
        ],
        "first_dealer_index": dealer,
        "end": end or {"type": "rounds", "rounds": 2},
    }


async def create_game(client, headers, **kw):
    r = await client.post("/api/v1/games", json=new_game(**kw), headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def player(game, name):
    return next(p["id"] for t in game["teams"] for p in t["players"] if p["name"] == name)


async def answered_board(client, headers, fake_llm):
    fake_llm.response = fake_response(merged_reading())
    board_id = (await start_scan(client, headers, team_a_name="Us", team_b_name="Them")).json()["scan_id"]
    r = await client.post(f"/api/v1/boards/{board_id}/answers", json={"answers": BOARD_ANSWERS}, headers=headers)
    assert r.status_code == 200, r.text
    return board_id


async def hand_scan(client, headers, fake_llm, cards=("KS", "3H")):
    fake_llm.response = fake_response(hand_output(list(cards)))
    r = await client.post("/api/v1/hands", files={"image": ("r.png", png_bytes(), "image/png")}, headers=headers)
    return r.json()["scan_id"]


async def test_create_game_seating_and_dealer(client, auth_headers):
    game = await create_game(client, auth_headers, dealer=1)
    ann, bob, cy, di = (player(game, n) for n in ("Ann", "Bob", "Cy", "Di"))
    assert game["seating"] == [ann, cy, bob, di]  # partners across
    assert game["first_dealer_id"] == cy and game["next_dealer_id"] == cy
    assert (game["next_round"], game["next_initial_meld"], game["status"]) == (1, 50, "active")
    assert [t["score"] for t in game["teams"]] == [0, 500] and game["leader"] == "B"
    listed = (await client.get("/api/v1/games", headers=auth_headers)).json()
    assert [g["id"] for g in listed] == [game["id"]]


async def test_round_scoring_and_game_totals(client, auth_headers, fake_llm):
    game = await create_game(client, auth_headers)
    board_id = await answered_board(client, auth_headers, fake_llm)
    ann_rack = await hand_scan(client, auth_headers, fake_llm)
    calls = len(fake_llm.calls)

    body = {
        "board_scan_id": board_id,
        "hands": [{"player_id": player(game, "Ann"), "scan_id": ann_rack}],
        "went_out_player_id": player(game, "Di"),
        "perfect_cut_player_ids": [player(game, "Bob"), player(game, "Cy")],
    }
    r = await client.post(f"/api/v1/games/{game['id']}/rounds", json=body, headers=auth_headers)
    assert r.status_code == 201, r.text
    rnd = r.json()
    us, them = rnd["score"]["teams"]
    # Us: 3000 bonuses + 335 table - 110 Ann's rack + 100 Bob's perfect cut
    assert us["total"] == 3325
    assert "Perfect cut (Bob)" in [line["label"] for line in us["lines"]]
    assert "Cards left in Ann's rack" in [line["label"] for line in us["lines"]]
    # Them: going out 2000 + 140 table + 100 Cy's perfect cut
    assert them["total"] == 2240
    assert rnd["number"] == 1 and rnd["dealer_id"] == player(game, "Ann")

    g = rnd["game"]
    assert [t["score"] for t in g["teams"]] == [3325, 2740] and g["leader"] == "A"
    assert g["rounds"][0]["totals"] == {"A": 3325, "B": 2240} and g["rounds"][0]["complete"] is True
    assert (g["next_round"], g["next_dealer_id"], g["next_initial_meld"]) == (2, player(game, "Cy"), 90)
    assert len(fake_llm.calls) == calls  # scoring a round never calls the model

    # Edit the round: add an adjustment for an unopened Foot.
    r = await client.patch(
        f"/api/v1/games/{game['id']}/rounds/1",
        json={"adjustments": [{"team": "B", "points": -60, "note": "Di's foot"}]},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["score"]["teams"][1]["total"] == 2180
    assert r.json()["went_out_player_id"] == player(game, "Di")  # untouched fields are kept
    got = (await client.get(f"/api/v1/games/{game['id']}/rounds/1", headers=auth_headers)).json()
    assert got["score"]["teams"][1]["total"] == 2180


async def test_game_ends_after_its_rounds(client, auth_headers, fake_llm):
    game = await create_game(client, auth_headers, end={"type": "rounds", "rounds": 1})
    board_id = await answered_board(client, auth_headers, fake_llm)
    url = f"/api/v1/games/{game['id']}/rounds"
    r = await client.post(url, json={"board_scan_id": board_id}, headers=auth_headers)
    assert r.json()["game"]["status"] == "finished"
    r = await client.post(url, json={"board_scan_id": board_id}, headers=auth_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "game_finished"


async def test_game_ends_at_target_score(client, auth_headers, fake_llm):
    game = await create_game(client, auth_headers, end={"type": "target", "target": 3000})
    board_id = await answered_board(client, auth_headers, fake_llm)
    r = await client.post(f"/api/v1/games/{game['id']}/rounds", json={"board_scan_id": board_id}, headers=auth_headers)
    # Us: 3000 + 335 with nobody's rack counted -> past 3,000
    assert r.json()["game"]["teams"][0]["score"] == 3335 and r.json()["game"]["status"] == "finished"


async def test_round_validation(client, auth_headers, fake_llm):
    game = await create_game(client, auth_headers)
    board_id = await answered_board(client, auth_headers, fake_llm)
    rack = await hand_scan(client, auth_headers, fake_llm)
    url = f"/api/v1/games/{game['id']}/rounds"
    ann = player(game, "Ann")

    cases = [
        ({"hands": [{"player_id": "nobody", "scan_id": rack}]}, "unknown_player"),
        ({"went_out_player_id": "nobody"}, "unknown_player"),
        ({"hands": [{"player_id": ann, "scan_id": rack}], "went_out_player_id": ann}, "went_out_has_rack"),
        ({"perfect_cut_player_ids": [ann, ann]}, "duplicate_player"),
    ]
    for extra, code in cases:
        r = await client.post(url, json={"board_scan_id": board_id, **extra}, headers=auth_headers)
        assert r.status_code == 422 and r.json()["error"]["code"] == code, (extra, r.text)

    r = await client.post(url, json={"board_scan_id": rack}, headers=auth_headers)  # a hand scan is not a board
    assert r.status_code == 404
    assert (await client.get(f"{url}/1", headers=auth_headers)).status_code == 404


async def test_bad_game_requests(client, auth_headers):
    r = await client.post("/api/v1/games", json=new_game(end={"type": "rounds"}), headers=auth_headers)
    assert r.status_code == 422
    r = await client.post("/api/v1/games", json=new_game(end={"type": "rounds", "rounds": 21}), headers=auth_headers)
    assert r.status_code == 422


async def test_games_are_private(client, auth_headers):
    game = await create_game(client, auth_headers)
    other = await register(client, "other@example.com")
    assert (await client.get(f"/api/v1/games/{game['id']}", headers=other)).status_code == 404
    assert (await client.get("/api/v1/games", headers=other)).json() == []
