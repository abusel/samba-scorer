import anthropic
import httpx
from sqlalchemy import func, select

from app.db import get_sessionmaker
from app.llm.identify_board import (
    IdentifyBoardLlmOutput,
    LlmCluster,
    LlmMeld,
    LlmMeldCardQuestion,
    LlmPhotoRequest,
    LlmPile,
    LlmRedThreePile,
    build_content,
    normalize,
)
from app.llm.images import prepare_image
from app.models import LlmJob, ScanPhoto
from tests.conftest import fake_response, png_bytes, register

URL = "/api/v1/boards"


def meld(kind, cards, *, owner="A", unsure=(), cut_off=False, photos=(1,)) -> LlmMeld:
    return LlmMeld(
        owner=owner, kind=kind, cards=list(cards), unsure_cards=list(unsure), cut_off=cut_off, photos=list(photos)
    )


_COLUMN = {"samba": "2000", "sevens": "2000", "wild": "2000", "clean": "500", "dirty": "300", "unknown": "unknown"}


def pile(category, top, *, owner="A", cut_off=False, photos=(1,)) -> LlmPile:
    """A scoring pile, described by the kind it should come out as (mapped to its column)."""
    return LlmPile(owner=owner, column=_COLUMN[category], top_card=top, cut_off=cut_off, photos=list(photos))


def red_threes(owner="A", *, cut_off=False, photos=(1,)) -> LlmRedThreePile:
    return LlmRedThreePile(owner=owner, cut_off=cut_off, photos=list(photos))


def output(
    melds=(),
    piles=(),
    reds=(),
    clusters=(),
    *,
    complete=True,
    requests=(),
    questions=(),
    outcome="identified",
    notes=None,
    layout_issues=(),
) -> IdentifyBoardLlmOutput:
    return IdentifyBoardLlmOutput(
        outcome=outcome,
        melds=list(melds),
        piles=list(piles),
        red_three_piles=list(reds),
        unassigned_clusters=list(clusters),
        complete=complete,
        photo_requests=list(requests),
        questions=list(questions),
        layout_issues=list(layout_issues),
        notes=notes,
    )


def empty_output(outcome: str, notes: str | None = None) -> IdentifyBoardLlmOutput:
    return output(complete=False, outcome=outcome, notes=notes)


# Roughly the example table, photographed from a Team A seat (bottom of the frame):
# Team A's open canastas across the top, its scoring piles cut off along the bottom edge;
# Team B's canastas on the right.
A_OPEN = [
    meld("canasta", ["6D", "6C", "6C", "6D", "6S", "6D"]),
    meld("wild_canasta", ["2H", "2D", "2C"]),
]
B_OPEN = [
    meld("canasta", ["JOKER", "KC", "KS", "KH", "KC", "KD"], owner="B"),
    meld("samba", ["6H", "7H", "8H", "9H", "10H"], owner="B"),
]
CUT_PILES = [pile("dirty", "5S", cut_off=True), pile("unknown", None, cut_off=True)]
REQUEST = LlmPhotoRequest(
    team="A", zone="scoring_piles", shoot_from_team="A", reason="The piles along the bottom edge of photo 1 are cut off"
)


def first_photo_reading() -> IdentifyBoardLlmOutput:
    return output([*A_OPEN, *B_OPEN], CUT_PILES, [red_threes("A")], complete=False, requests=[REQUEST])


def merged_reading() -> IdentifyBoardLlmOutput:
    piles = [
        pile("dirty", "5S", photos=(1, 2)),
        pile("samba", "9D", photos=(2,)),
        pile("clean", "QS", photos=(2,)),
    ]
    return output([*A_OPEN, *B_OPEN], piles, [red_threes("A")])


async def balance(client, headers) -> int:
    return (await client.get("/api/v1/me", headers=headers)).json()["credit_balance"]


async def photo_count() -> int:
    async with get_sessionmaker()() as s:
        return await s.scalar(select(func.count()).select_from(ScanPhoto))


def upload():
    return {"image": ("table.png", png_bytes(), "image/png")}


async def start_scan(client, headers, *, taken_from="A", **names):
    data = {"taken_from_team": taken_from, **names}
    return await client.post(URL, files=upload(), data=data, headers=headers)


async def add_photo(client, headers, scan_id, taken_from="A"):
    return await client.post(
        f"{URL}/{scan_id}/photos", files=upload(), data={"taken_from_team": taken_from}, headers=headers
    )


async def test_cut_off_scoring_piles_request_a_photo_then_complete(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(first_photo_reading())
    r = await start_scan(client, auth_headers, team_a_name="Us", team_b_name="Them")
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["status"] == "needs_more_photos"
    assert first["credit_balance"] == 3  # 5 signup - 2 for the scan

    us, them = first["teams"]
    assert (us["key"], us["name"], them["key"], them["name"]) == ("A", "Us", "B", "Them")
    assert [m["kind"] for m in us["open_melds"]] == ["canasta", "wild_canasta"]
    assert us["scoring_piles"][0] == {
        "category": "dirty",
        "top_card": {"rank": "5", "suit": "spades", "confidence": "high"},
        "cut_off": True,
        "photos": [1],
    }
    assert us["red_three_pile"] == {"cut_off": False, "photos": [1]}
    assert them["red_three_pile"] is None
    assert them["open_melds"][0]["cards"][0] == {"rank": "JOKER", "suit": None, "confidence": "high"}

    [req] = first["photo_requests"]
    assert req["team"] == "A" and req["zone"] == "scoring_piles" and req["shoot_from_team"] == "A"
    assert req["team_name"] == "Us" and req["shoot_from_team_name"] == "Us"
    assert req["message"] == (
        "The piles along the bottom edge of photo 1 are cut off. "
        "Take another photo of Us's scoring piles from Us's side of the table."
    )

    fake_llm.response = fake_response(merged_reading())
    r = await add_photo(client, auth_headers, first["scan_id"], taken_from="A")
    assert r.status_code == 200, r.text
    second = r.json()
    assert second["status"] == "complete" and second["photo_requests"] == []
    assert [p["category"] for p in second["teams"][0]["scoring_piles"]] == ["dirty", "samba", "clean"]
    assert second["photo_count"] == 2 and second["credit_balance"] == 3  # extra photos are free

    # The second call saw both photos, each labelled with the seat it was taken from.
    content = fake_llm.calls[1]["messages"][0]["content"]
    labels = [b["text"] for b in content if b["type"] == "text"][:2]
    assert labels[0].startswith("Photo 1, taken from a Team A seat")
    assert labels[1].startswith("Photo 2, taken from a Team A seat")
    assert sum(b["type"] == "image" for b in content) == 2

    assert (await client.get(f"{URL}/{first['scan_id']}", headers=auth_headers)).json() == second


def test_photo_labels_describe_seating_from_each_side():
    img = prepare_image(png_bytes())
    content = build_content([(img, "A"), (img, "B")])
    texts = [b["text"] for b in content if b["type"] == "text"]
    assert "Team A is near and far, Team B is left and right" in texts[0]
    assert "Team B is near and far, Team A is left and right" in texts[1]


async def test_taken_from_team_is_required_and_validated(client, auth_headers, fake_llm):
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 422
    r = await client.post(URL, files=upload(), data={"taken_from_team": "C"}, headers=auth_headers)
    assert r.status_code == 422
    assert fake_llm.calls == []


async def test_default_team_names_and_generic_request(client, auth_headers, fake_llm):
    out = first_photo_reading()
    out.photo_requests = [
        LlmPhotoRequest(team=None, zone="table", shoot_from_team=None, reason="A hand covers a meld.")
    ]
    fake_llm.response = fake_response(out)
    body = (await start_scan(client, auth_headers)).json()
    assert [t["name"] for t in body["teams"]] == ["Team A", "Team B"]
    assert body["photo_requests"][0]["message"] == "A hand covers a meld. Take another photo of the table."


async def test_photo_cap_turns_status_incomplete(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(first_photo_reading())
    scan_id = (await start_scan(client, auth_headers)).json()["scan_id"]
    for expected in ("needs_more_photos", "incomplete"):  # cap is 3 in tests
        body = (await add_photo(client, auth_headers, scan_id)).json()
        assert body["status"] == expected
    assert body["can_add_photo"] is False and len(body["photo_requests"]) == 1

    r = await add_photo(client, auth_headers, scan_id)
    assert r.status_code == 409 and r.json()["error"]["code"] == "photo_limit_reached"


async def test_first_photo_not_a_board_refunds_and_fails_scan(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(empty_output("no_board", "That's a rack."))
    r = await start_scan(client, auth_headers)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "no_board_detected" and err["message"] == "That's a rack."
    assert await balance(client, auth_headers) == 5


async def test_bad_extra_photo_is_dropped_and_scan_kept(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(first_photo_reading())
    scan_id = (await start_scan(client, auth_headers)).json()["scan_id"]

    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    fake_llm.error = anthropic.InternalServerError("boom", response=httpx.Response(500, request=req), body=None)
    r = await add_photo(client, auth_headers, scan_id, taken_from="B")
    assert r.status_code == 502
    assert await photo_count() == 1
    assert await balance(client, auth_headers) == 3  # the scan's own charge stands

    fake_llm.error = None
    fake_llm.response = fake_response(empty_output("unreadable"))
    r = await add_photo(client, auth_headers, scan_id)
    assert r.status_code == 422 and r.json()["error"]["code"] == "board_unreadable"
    assert await photo_count() == 1

    got = (await client.get(f"{URL}/{scan_id}", headers=auth_headers)).json()
    assert got["status"] == "needs_more_photos" and got["photo_count"] == 1


async def test_llm_failure_on_first_photo_refunds(client, auth_headers, fake_llm):
    fake_llm.error = TypeError("no credentials")
    r = await start_scan(client, auth_headers)
    assert r.status_code == 500
    assert await balance(client, auth_headers) == 5
    async with get_sessionmaker()() as s:
        [job] = list(await s.scalars(select(LlmJob)))
    assert job.status == "failed" and job.scan_id is not None


async def test_scans_are_private(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(first_photo_reading())
    scan_id = (await start_scan(client, auth_headers)).json()["scan_id"]
    other = await register(client, "other@example.com")
    assert (await client.get(f"{URL}/{scan_id}", headers=other)).status_code == 404
    assert (await add_photo(client, other, scan_id)).status_code == 404


def test_normalize_distrusts_complete_when_something_is_cut_off():
    out = merged_reading()
    out.piles.append(pile("clean", "QC", owner="B", cut_off=True))
    reading = normalize(out, photo_count=2)
    assert reading.complete is False
    assert [r.zone for r in reading.photo_requests] == ["table"]


def test_normalize_groups_by_owner_and_derives_rank_and_suit():
    reading = normalize(merged_reading(), photo_count=2)
    a, b = reading.team_a, reading.team_b
    assert [(m.kind, m.rank, m.suit) for m in a.open_melds] == [("canasta", "6", None), ("wild_canasta", None, None)]
    assert [(m.kind, m.rank, m.suit) for m in b.open_melds] == [("canasta", "K", None), ("samba", None, "hearts")]
    assert b.open_melds[0].cards[0].rank == "JOKER" and b.open_melds[0].cards[0].suit is None
    assert [p.top_card.suit for p in a.scoring_piles] == ["spades", "diamonds", "spades"]


def test_normalize_unsure_cards_and_bad_codes():
    out = output([meld("canasta", ["8H", "8?", "8S", "8D"], unsure=[3])])
    [m] = normalize(out, photo_count=1).team_a.open_melds
    # "8?" doesn't parse and is dropped; the unsure marker on index 3 moves to the kept 8D.
    assert [(c.suit, c.confidence) for c in m.cards] == [("hearts", "high"), ("spades", "high"), ("diamonds", "low")]


def test_normalize_keeps_unassigned_and_cleans_fields():
    odd = meld("samba", ["4S", "5S", "6S"], owner="U1", photos=(1, 7))
    out = merged_reading()
    out.melds.append(odd)
    out.unassigned_clusters = [
        LlmCluster(id="U0", location="Nothing here"),
        LlmCluster(id="U1", location="Bottom-left corner"),
    ]
    reading = normalize(out, photo_count=2)
    [u] = reading.unassigned  # empty cluster dropped
    m = u.open_melds[0]
    assert u.location == "Bottom-left corner"
    assert m.rank is None and m.suit == "spades" and m.photos == [1]


def test_normalize_unknown_owner_becomes_an_unassigned_cluster():
    out = output([meld("canasta", ["9C", "9D", "9H"], owner="north side")])
    reading = normalize(out, photo_count=1)
    assert reading.team_a.is_empty() and len(reading.unassigned) == 1
    assert reading.unassigned[0].location == "Not specified"


def test_normalize_accepts_team_prefixed_owners():
    reading = normalize(output([meld("canasta", ["9C", "9D", "9H"], owner="Team B")]), photo_count=1)
    assert len(reading.team_b.open_melds) == 1


def test_normalize_maps_question_meld_index_to_owner_and_position():
    q = lambda mi, ci: LlmMeldCardQuestion(  # noqa: E731
        kind="which_card", card_index=ci, candidates=["KS", "KC"], reason="r", meld_index=mi
    )
    out = merged_reading()
    out.questions = [q(2, 2), q(9, 0), q(2, 99)]
    [kept] = normalize(out, photo_count=2).questions
    assert (kept.owner, kept.meld_index, kept.card_index) == ("B", 0, 2)
    assert [c.suit for c in kept.candidates] == ["spades", "clubs"]


def test_normalize_identified_but_empty_is_unreadable():
    out = empty_output("identified")
    out.complete = True
    reading = normalize(out, photo_count=1)
    assert reading.outcome == "unreadable"


def test_cut_off_red_three_pile_blocks_complete():
    out = merged_reading()
    out.red_three_piles.append(red_threes("B", cut_off=True, photos=(1, 9)))
    reading = normalize(out, photo_count=2)
    assert reading.complete is False
    assert reading.team_b.red_three_pile.photos == [1]


def test_red_three_pile_alone_counts_as_unassigned_content():
    out = merged_reading()
    out.unassigned_clusters = [LlmCluster(id="U0", location="Near the discard holder")]
    out.red_three_piles.append(red_threes("U0"))
    assert len(normalize(out, photo_count=2).unassigned) == 1


def test_pile_conventions_fill_in_obvious_categories():
    out = output(piles=[pile("unknown", "JOKER"), pile("unknown", "7D"), pile("unknown", "AD")])
    piles = normalize(out, photo_count=1).team_a.scoring_piles
    assert [p.category for p in piles] == ["wild", "sevens", "unknown"]


def test_pile_conventions_flag_layout_problems():
    out = output(
        piles=[pile("clean", "QS"), pile("dirty", "5H"), pile("clean", "JOKER", owner="B"), pile("clean", "4H")],
        layout_issues=["The dirty group sits left of the clean group."],
    )
    issues = normalize(out, photo_count=1).layout_issues
    assert issues == [
        "The dirty group sits left of the clean group.",
        "{team:A}'s clean canasta pile has the black Q♠ on top; clean canastas should have a red card on top.",
        "{team:A}'s dirty canasta pile has the red 5♥ on top; dirty canastas should have a black card on top.",
        "{team:B}'s clean pile has the joker on top; wild cards on top belong in the 2,000s.",
    ]


async def test_layout_issues_reach_the_player_with_team_names(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(output(piles=[pile("clean", "QS")]))
    body = (await start_scan(client, auth_headers, team_a_name="Us", team_b_name="Them")).json()
    assert body["layout_issues"] == [
        "Us's clean canasta pile has the black Q♠ on top; clean canastas should have a red card on top."
    ]


def test_cut_off_melds_and_no_scoring_area_gets_a_photo_request():
    out = output(
        [
            meld("canasta", ["9C", "9D", "9H"]),
            meld("samba", ["10H", "JH"], cut_off=True),  # really a column of scoring piles off the edge
            meld("canasta", ["KC", "KD", "KH"], owner="B"),  # B: melds, nothing closed yet, nothing cut off
        ],
    )
    reading = normalize(out, photo_count=1)
    assert reading.complete is False
    [req] = reading.photo_requests
    assert (req.team, req.zone, req.shoot_from_team) == ("A", "scoring_piles", "A")
    assert "couldn't find this team's scoring area" in req.reason


def test_meld_kind_follows_from_the_cards_not_the_label():
    out = output(
        [
            meld("samba", ["QC", "QC", "QD", "QH"]),  # matching ranks: a canasta, whatever it was called
            meld("samba", ["6D", "6C", "2H"]),  # with a wild: still a canasta
            meld("canasta", ["6H", "7H", "8H", "9H"]),  # a same-suit run: a samba
            meld("canasta", ["2H", "JOKER"]),  # only wilds
            meld("samba", ["10H"], cut_off=True),  # one card: can't tell, keep the label
        ]
    )
    melds = normalize(out, photo_count=1).team_a.open_melds
    assert [(m.kind, m.rank, m.suit) for m in melds] == [
        ("canasta", "Q", None),
        ("canasta", "6", None),
        ("samba", None, "hearts"),
        ("wild_canasta", None, None),
        ("samba", None, "hearts"),
    ]


def test_pile_kind_comes_from_its_column_not_its_colour():
    out = output(
        piles=[
            LlmPile(owner="A", column="2000", top_card="AD", cut_off=False, photos=[1]),  # red-topped samba
            LlmPile(owner="A", column="2000", top_card="QS", cut_off=False, photos=[1]),  # black-topped samba
            LlmPile(owner="A", column="2000", top_card="7D", cut_off=False, photos=[1]),
            LlmPile(owner="A", column="2000", top_card="JOKER", cut_off=False, photos=[1]),
            LlmPile(owner="A", column="500", top_card="4H", cut_off=False, photos=[1]),
            LlmPile(owner="A", column="300", top_card="5S", cut_off=False, photos=[1]),
            LlmPile(owner="A", column="unknown", top_card="KH", cut_off=True, photos=[1]),
        ]
    )
    reading = normalize(out, photo_count=1)
    assert [p.category for p in reading.team_a.scoring_piles] == [
        "samba", "samba", "sevens", "wild", "clean", "dirty", "unknown"
    ]  # fmt: skip
    assert reading.layout_issues == []


async def test_several_photos_at_once_are_read_in_one_call(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(first_photo_reading())
    files = [("image", (f"t{i}.png", png_bytes(), "image/png")) for i in range(2)]
    r = await client.post(URL, files=files, data={"taken_from_team": "A"}, headers=auth_headers)
    assert r.status_code == 201, r.text
    assert r.json()["photo_count"] == 2 and len(fake_llm.calls) == 1
    content = fake_llm.calls[0]["messages"][0]["content"]
    assert sum(b["type"] == "image" for b in content) == 2

    # Cap is 3 in tests: one more fits, two more don't.
    scan_id = r.json()["scan_id"]
    two = [("image", (f"u{i}.png", png_bytes(), "image/png")) for i in range(2)]
    r = await client.post(f"{URL}/{scan_id}/photos", files=two, data={"taken_from_team": "B"}, headers=auth_headers)
    assert r.status_code == 409 and r.json()["error"]["details"]["room"] == 1
    assert len(fake_llm.calls) == 1  # nothing was read

    fake_llm.response = fake_response(merged_reading())
    r = await client.post(f"{URL}/{scan_id}/photos", files=two[:1], data={"taken_from_team": "B"}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["photo_count"] == 3 and len(fake_llm.calls) == 2
