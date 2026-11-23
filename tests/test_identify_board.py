import anthropic
import httpx
from sqlalchemy import func, select

from app.db import get_sessionmaker
from app.llm.card_schema import LlmCard
from app.llm.identify_board import (
    IdentifyBoardLlmOutput,
    LlmMeld,
    LlmPhotoRequest,
    LlmPile,
    LlmRedThreePile,
    LlmTeamCards,
    LlmUnassigned,
    build_content,
    normalize,
)
from app.llm.images import prepare_image
from app.models import LlmJob, ScanPhoto
from tests.conftest import fake_response, png_bytes, register

URL = "/api/v1/boards"


def card(rank: str, suit: str | None = None, confidence: str = "high") -> LlmCard:
    return LlmCard(rank=rank, suit=suit, confidence=confidence)


def meld(kind, cards, *, rank=None, suit=None, cut_off=False, photos=(1,)) -> LlmMeld:
    return LlmMeld(kind=kind, rank=rank, suit=suit, cards=cards, cut_off=cut_off, photos=list(photos))


def pile(category, top, *, cut_off=False, photos=(1,)) -> LlmPile:
    return LlmPile(category=category, top_card=top, cut_off=cut_off, photos=list(photos))


def team(open_melds=(), piles=(), red_three_pile=None) -> LlmTeamCards:
    return LlmTeamCards(open_melds=list(open_melds), scoring_piles=list(piles), red_three_pile=red_three_pile)


RED_THREES = LlmRedThreePile(cut_off=False, photos=[1])


def empty_output(outcome: str, notes: str | None = None) -> IdentifyBoardLlmOutput:
    return IdentifyBoardLlmOutput(
        outcome=outcome,
        team_a=team(),
        team_b=team(),
        unassigned=[],
        complete=False,
        photo_requests=[],
        questions=[],
        notes=notes,
    )


# Roughly the example table, photographed from a Team A seat (bottom of the frame):
# Team A's open canastas across the top, its scoring piles cut off along the bottom edge;
# Team B's canastas on the right.
A_OPEN = [
    meld("canasta", [card("6", s) for s in ("diamonds", "clubs", "clubs", "diamonds", "spades", "diamonds")], rank="6"),
    meld("wild_canasta", [card("2", "hearts"), card("2", "diamonds"), card("2", "clubs")]),
]
B_OPEN = [
    meld(
        "canasta",
        [card("JOKER"), *[card("K", s) for s in ("clubs", "spades", "hearts", "clubs", "diamonds")]],
        rank="K",
    ),
    meld("samba", [card(r, "hearts") for r in ("6", "7", "8", "9", "10")], suit="hearts"),
]
CUT_PILES = [pile("dirty", card("5", "spades"), cut_off=True), pile("unknown", None, cut_off=True)]
REQUEST = LlmPhotoRequest(
    team="A", zone="scoring_piles", shoot_from_team="A", reason="The piles along the bottom edge of photo 1 are cut off"
)


def first_photo_reading() -> IdentifyBoardLlmOutput:
    return IdentifyBoardLlmOutput(
        outcome="identified",
        team_a=team(A_OPEN, CUT_PILES, RED_THREES),
        team_b=team(B_OPEN),
        unassigned=[],
        complete=False,
        photo_requests=[REQUEST],
        questions=[],
        notes=None,
    )


def merged_reading() -> IdentifyBoardLlmOutput:
    piles = [
        pile("dirty", card("5", "spades"), photos=(1, 2)),
        pile("samba", card("9", "diamonds"), photos=(2,)),
        pile("clean", card("Q", "spades"), photos=(2,)),
    ]
    return IdentifyBoardLlmOutput(
        outcome="identified",
        team_a=team(A_OPEN, piles, RED_THREES),
        team_b=team(B_OPEN),
        unassigned=[],
        complete=True,
        photo_requests=[],
        questions=[],
        notes=None,
    )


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
    out.team_b = team(B_OPEN, [pile("clean", card("Q", "clubs"), cut_off=True)])
    reading = normalize(out, photo_count=2)
    assert reading.complete is False
    assert [r.zone for r in reading.photo_requests] == ["table"]


def test_normalize_keeps_unassigned_and_cleans_fields():
    odd = meld(
        "samba", [card("4", "spades"), card("5", "spades"), card("6", "spades")], rank="4", suit="spades", photos=(1, 7)
    )
    out = merged_reading()
    out.unassigned = [
        LlmUnassigned(location="Bottom-left corner", open_melds=[odd], scoring_piles=[], red_three_pile=None),
        LlmUnassigned(location="Nothing here", open_melds=[], scoring_piles=[], red_three_pile=None),
    ]
    reading = normalize(out, photo_count=2)
    [u] = reading.unassigned  # empty cluster dropped
    m = u.open_melds[0]
    assert u.location == "Bottom-left corner"
    assert m.rank is None and m.suit == "spades" and m.photos == [1]


def test_normalize_identified_but_empty_is_unreadable():
    out = empty_output("identified")
    out.complete = True
    reading = normalize(out, photo_count=1)
    assert reading.outcome == "unreadable"


def test_cut_off_red_three_pile_blocks_complete():
    out = merged_reading()
    out.team_b = team(B_OPEN, [], LlmRedThreePile(cut_off=True, photos=[1, 9]))
    reading = normalize(out, photo_count=2)
    assert reading.complete is False
    assert reading.team_b.red_three_pile.photos == [1]


def test_red_three_pile_alone_counts_as_unassigned_content():
    out = merged_reading()
    out.unassigned = [
        LlmUnassigned(location="Near the discard holder", open_melds=[], scoring_piles=[], red_three_pile=RED_THREES)
    ]
    assert len(normalize(out, photo_count=2).unassigned) == 1
