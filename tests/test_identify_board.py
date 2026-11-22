import anthropic
import httpx
from sqlalchemy import func, select

from app.db import get_sessionmaker
from app.llm.card_schema import LlmCard
from app.llm.identify_board import IdentifyBoardLlmOutput, LlmArea, LlmMeld, normalize
from app.models import BoardScanPhoto, LlmJob
from tests.conftest import fake_response, png_bytes

URL = "/api/v1/boards"


def card(rank: str, suit: str | None = None, confidence: str = "high") -> LlmCard:
    return LlmCard(rank=rank, suit=suit, confidence=confidence)


def meld(kind: str, cards: list[LlmCard], *, rank=None, suit=None, cut_off=False, photos=(1,)) -> LlmMeld:
    return LlmMeld(kind=kind, rank=rank, suit=suit, cards=cards, stacked=False, cut_off=cut_off, photos=list(photos))


# Roughly the example table: one area fully visible, one running off the bottom edge.
KINGS = meld(
    "canasta", [card("JOKER"), *[card("K", s) for s in ("clubs", "spades", "hearts", "clubs", "diamonds")]], rank="K"
)
WILDS = meld("wild_canasta", [card("JOKER"), card("2", "hearts")])
HEARTS_RUN = meld("samba", [card(r, "hearts") for r in ("6", "7", "8", "9", "10")], suit="hearts")
FIVES_CUT = meld("canasta", [card("5", "spades")], rank="5", cut_off=True)

AREA_RIGHT = LlmArea(
    label="A", location="Center right, next to the empty wooden rack", melds=[KINGS, WILDS], red_threes=[]
)
AREA_BOTTOM = LlmArea(
    label="B", location="Bottom edge", melds=[HEARTS_RUN, FIVES_CUT], red_threes=[card("3", "hearts")]
)
CUT_OFF_MSG = "The melds along the bottom edge are cut off. Take a photo from that side of the table."


def first_photo_reading() -> IdentifyBoardLlmOutput:
    return IdentifyBoardLlmOutput(
        outcome="identified", areas=[AREA_RIGHT, AREA_BOTTOM], complete=False, missing_areas=[CUT_OFF_MSG], notes=None
    )


def merged_reading() -> IdentifyBoardLlmOutput:
    fives = meld("canasta", [card("5", "spades"), card("5", "clubs"), card("2", "clubs")], rank="5", photos=(1, 2))
    bottom = AREA_BOTTOM.model_copy(update={"melds": [HEARTS_RUN, fives]})
    return IdentifyBoardLlmOutput(
        outcome="identified", areas=[AREA_RIGHT, bottom], complete=True, missing_areas=[], notes=None
    )


async def balance(client, headers) -> int:
    return (await client.get("/api/v1/me", headers=headers)).json()["credit_balance"]


async def photo_count() -> int:
    async with get_sessionmaker()() as s:
        return await s.scalar(select(func.count()).select_from(BoardScanPhoto))


def upload():
    return {"image": ("table.png", png_bytes(), "image/png")}


async def test_cut_off_board_asks_for_another_photo_then_completes(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(first_photo_reading())
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["status"] == "needs_more_photos"
    assert first["missing_areas"] == [CUT_OFF_MSG]
    assert first["photo_count"] == 1 and first["can_add_photo"] is True
    assert [a["label"] for a in first["areas"]] == ["A", "B"]
    assert first["areas"][0]["melds"][0]["cards"][0] == {"rank": "JOKER", "suit": None, "confidence": "high"}
    assert first["areas"][1]["red_threes"] == [{"rank": "3", "suit": "hearts", "confidence": "high"}]
    assert first["credit_balance"] == 3  # 5 signup - 2 for the scan

    fake_llm.response = fake_response(merged_reading())
    r = await client.post(f"{URL}/{first['scan_id']}/photos", files=upload(), headers=auth_headers)
    assert r.status_code == 200, r.text
    second = r.json()
    assert second["status"] == "complete" and second["missing_areas"] == []
    assert second["photo_count"] == 2
    assert len(second["areas"][1]["melds"][1]["cards"]) == 3
    assert second["credit_balance"] == 3  # extra photos are free

    # The second call saw both photos, labelled in order.
    content = fake_llm.calls[1]["messages"][0]["content"]
    assert [b["text"] for b in content if b["type"] == "text"][:2] == ["Photo 1:", "Photo 2:"]
    assert sum(b["type"] == "image" for b in content) == 2

    got = (await client.get(f"{URL}/{first['scan_id']}", headers=auth_headers)).json()
    assert got == second


async def test_photo_cap_turns_status_incomplete(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(first_photo_reading())
    scan_id = (await client.post(URL, files=upload(), headers=auth_headers)).json()["scan_id"]
    for expected in ("needs_more_photos", "incomplete"):  # cap is 3 in tests
        body = (await client.post(f"{URL}/{scan_id}/photos", files=upload(), headers=auth_headers)).json()
        assert body["status"] == expected
    assert body["can_add_photo"] is False and body["missing_areas"] == [CUT_OFF_MSG]

    r = await client.post(f"{URL}/{scan_id}/photos", files=upload(), headers=auth_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "photo_limit_reached"


async def test_first_photo_not_a_board_refunds_and_fails_scan(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(
        IdentifyBoardLlmOutput(outcome="no_board", areas=[], complete=False, missing_areas=[], notes="That's a rack.")
    )
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "no_board_detected" and err["message"] == "That's a rack."
    assert await balance(client, auth_headers) == 5


async def test_bad_extra_photo_is_dropped_and_scan_kept(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(first_photo_reading())
    scan_id = (await client.post(URL, files=upload(), headers=auth_headers)).json()["scan_id"]

    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    fake_llm.error = anthropic.InternalServerError("boom", response=httpx.Response(500, request=req), body=None)
    r = await client.post(f"{URL}/{scan_id}/photos", files=upload(), headers=auth_headers)
    assert r.status_code == 502
    assert await photo_count() == 1
    assert await balance(client, auth_headers) == 3  # the scan's own charge stands

    fake_llm.error = None
    fake_llm.response = fake_response(
        IdentifyBoardLlmOutput(outcome="unreadable", areas=[], complete=False, missing_areas=[], notes=None)
    )
    r = await client.post(f"{URL}/{scan_id}/photos", files=upload(), headers=auth_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "board_unreadable"
    assert await photo_count() == 1

    got = (await client.get(f"{URL}/{scan_id}", headers=auth_headers)).json()
    assert got["status"] == "needs_more_photos" and got["photo_count"] == 1


async def test_llm_failure_on_first_photo_refunds(client, auth_headers, fake_llm):
    fake_llm.error = TypeError("no credentials")
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 500
    assert await balance(client, auth_headers) == 5
    async with get_sessionmaker()() as s:
        [job] = list(await s.scalars(select(LlmJob)))
    assert job.status == "failed" and job.board_scan_id is not None


async def test_scans_are_private(client, auth_headers, fake_llm):
    from tests.conftest import register

    fake_llm.response = fake_response(first_photo_reading())
    scan_id = (await client.post(URL, files=upload(), headers=auth_headers)).json()["scan_id"]
    other = await register(client, "other@example.com")
    assert (await client.get(f"{URL}/{scan_id}", headers=other)).status_code == 404
    assert (await client.post(f"{URL}/{scan_id}/photos", files=upload(), headers=other)).status_code == 404


def test_normalize_distrusts_complete_when_a_meld_is_cut_off():
    out = IdentifyBoardLlmOutput(outcome="identified", areas=[AREA_BOTTOM], complete=True, missing_areas=[], notes=None)
    reading = normalize(out, photo_count=1)
    assert reading.complete is False and len(reading.missing_areas) == 1


def test_normalize_clears_fields_that_dont_fit_the_meld_kind():
    odd = meld(
        "samba", [card("4", "spades"), card("5", "spades"), card("6", "spades")], rank="4", suit="spades", photos=(1, 7)
    )
    out = IdentifyBoardLlmOutput(
        outcome="identified",
        areas=[
            LlmArea(label="A", location="top", melds=[odd], red_threes=[]),
            LlmArea(label="B", location="x", melds=[], red_threes=[]),
        ],
        complete=True,
        missing_areas=[],
        notes=None,
    )
    reading = normalize(out, photo_count=2)
    [area] = reading.areas  # empty area dropped
    m = area.melds[0]
    assert m.rank is None and m.suit == "spades" and m.photos == [1]
