import io

import anthropic
import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from app.db import get_sessionmaker
from app.llm.card_schema import LlmCardQuestionFields
from app.llm.identify_hand import IdentifyHandLlmOutput, build_content, normalize
from app.llm.images import prepare_image
from app.models import LlmJob
from tests.conftest import fake_response, png_bytes

URL = "/api/v1/hands"


def hand_output(
    cards, *, unsure=(), complete=True, photo_requests=(), questions=(), notes=None, outcome="identified", tops=("up",)
):
    return IdentifyHandLlmOutput(
        outcome=outcome,
        cards=list(cards),
        unsure_cards=list(unsure),
        complete=complete,
        photo_requests=list(photo_requests),
        questions=list(questions),
        card_tops_point=list(tops),
        notes=notes,
    )


def upload(data: bytes | None = None, name: str = "rack.png", ctype: str = "image/png"):
    return {"image": (name, data if data is not None else png_bytes(), ctype)}


async def balance(client, headers) -> int:
    return (await client.get("/api/v1/me", headers=headers)).json()["credit_balance"]


async def jobs() -> list[LlmJob]:
    async with get_sessionmaker()() as s:
        return list(await s.scalars(select(LlmJob)))


SEVENS = ["7H", "7H"]  # six decks: duplicates are real


async def test_identified_hand(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(
        hand_output(
            [*SEVENS, "JOKER", "3D"],
            unsure=[3],
            notes="The rightmost card is partly covered.",
        )
    )
    r = await client.post(URL, files=upload(), data={"player_name": "Sam", "team": "B"}, headers=auth_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "complete" and body["photo_requests"] == []
    assert body["card_count"] == 4 and body["low_confidence_count"] == 1
    assert body["cards"][2] == {"rank": "JOKER", "suit": None, "confidence": "high"}
    assert (body["player_name"], body["team"]) == ("Sam", "B")
    assert body["credit_balance"] == 4  # charged once
    assert body["questions_remaining"] == 1  # the low-confidence 3♦ gets a "which card?" question

    from app.config import get_settings

    call = fake_llm.calls[0]
    assert call["model"] == get_settings().hand_llm_model
    assert call["output_config"] == {"effort": get_settings().hand_llm_effort}
    assert call["messages"][0]["content"][0]["source"]["media_type"] == "image/png"

    [job] = await jobs()
    assert job.status == "succeeded" and job.input_tokens == 1500 and job.scan_id is not None


async def test_model_requests_a_closer_photo_then_completes(client, auth_headers, fake_llm):
    request = "The right end of the rack is cut off. Take a closer photo of the right half."
    fake_llm.response = fake_response(hand_output(SEVENS, complete=False, photo_requests=[request]))
    first = (await client.post(URL, files=upload(), headers=auth_headers)).json()
    assert first["status"] == "needs_more_photos" and first["photo_requests"] == [request]

    fake_llm.response = fake_response(hand_output([*SEVENS, "KS"]))
    r = await client.post(f"{URL}/{first['scan_id']}/photos", files=upload(), headers=auth_headers)
    assert r.status_code == 200, r.text
    second = r.json()
    assert second["status"] == "complete" and second["card_count"] == 3 and second["photo_count"] == 2
    assert second["credit_balance"] == 4  # extra photos are free

    content = fake_llm.calls[1]["messages"][0]["content"]
    assert sum(b["type"] == "image" for b in content) == 2
    assert (await client.get(f"{URL}/{first['scan_id']}", headers=auth_headers)).json() == second


async def test_hand_photo_cap(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(hand_output(SEVENS, complete=False, photo_requests=["Glare on the left."]))
    scan_id = (await client.post(URL, files=upload(), headers=auth_headers)).json()["scan_id"]
    for expected in ("needs_more_photos", "incomplete"):  # cap is 3 by default
        body = (await client.post(f"{URL}/{scan_id}/photos", files=upload(), headers=auth_headers)).json()
        assert body["status"] == expected
    r = await client.post(f"{URL}/{scan_id}/photos", files=upload(), headers=auth_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "photo_limit_reached"


@pytest.mark.parametrize(("outcome", "code"), [("no_rack", "no_rack_detected"), ("unreadable", "hand_unreadable")])
async def test_no_hand_is_error_and_refunded(client, auth_headers, fake_llm, outcome, code):
    fake_llm.response = fake_response(hand_output([], complete=False, outcome=outcome, notes="Retake closer."))
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == code and err["message"] == "Retake closer." and "job_id" in err["details"]
    assert await balance(client, auth_headers) == 5  # charged then refunded
    [job] = await jobs()
    assert job.status == "failed" and job.error_code == code and job.credits_charged == 0


async def test_refusal(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(None, stop_reason="refusal")
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "image_rejected"
    assert await balance(client, auth_headers) == 5


async def test_provider_error(client, auth_headers, fake_llm):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    fake_llm.error = anthropic.InternalServerError("boom", response=httpx.Response(500, request=req), body=None)
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 502 and r.json()["error"]["code"] == "llm_unavailable"
    assert await balance(client, auth_headers) == 5


async def test_unexpected_error_closes_job_and_refunds(client, auth_headers, fake_llm):
    fake_llm.error = TypeError("Could not resolve authentication method.")
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error"
    assert await balance(client, auth_headers) == 5
    [job] = await jobs()
    assert job.status == "failed" and job.credits_charged == 0


async def test_insufficient_credits(client, auth_headers, fake_llm, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "hand_scan_credit_cost", 50)
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 402 and r.json()["error"]["code"] == "insufficient_credits"
    assert fake_llm.calls == [] and await jobs() == []


async def test_requires_auth(client, fake_llm):
    assert (await client.post(URL, files=upload())).status_code == 401


async def test_invalid_image(client, auth_headers, fake_llm):
    r = await client.post(URL, files=upload(b"not an image", "x.png"), headers=auth_headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_image"
    assert fake_llm.calls == []


async def test_board_scan_ids_are_not_hand_scans(client, auth_headers, fake_llm):
    from tests.test_identify_board import first_photo_reading, start_scan

    fake_llm.response = fake_response(first_photo_reading())
    board_id = (await start_scan(client, auth_headers)).json()["scan_id"]
    r = await client.get(f"{URL}/{board_id}", headers=auth_headers)
    assert r.status_code == 404 and r.json()["error"]["code"] == "scan_not_found"


@pytest.mark.parametrize(
    ("model", "sends_fallback"),
    [("claude-opus-5-5", True), ("claude-sonnet-5-5", True), ("claude-haiku-5-5", False)],
)
async def test_refusal_fallback_only_for_models_that_support_it(fake_llm, model, sends_fallback):
    from app.llm.client import LlmOptions
    from app.llm.identify_hand import identify_hand

    fake_llm.response = fake_response(hand_output(["KC"]), model=model)
    await identify_hand(fake_llm, [prepare_image(png_bytes())], LlmOptions(model=model, effort="low", max_tokens=100))
    call = fake_llm.calls[0]
    assert ("fallbacks" in call) is sends_fallback and ("betas" in call) is sends_fallback


# ---- normalize / content ----


def test_normalize_parses_codes_and_unsure_cards():
    reading = normalize(hand_output(["10H", "joker", "k", "Q♠", "ZZ", "2C"], unsure=[2, 5]))
    got = [(c.rank, c.suit, c.confidence) for c in reading.cards]
    # "ZZ" can't be read and is dropped; "k" is a king whose suit wasn't visible.
    assert got == [
        ("10", "hearts", "high"),
        ("JOKER", None, "high"),
        ("K", None, "low"),
        ("Q", "spades", "high"),
        ("2", "clubs", "low"),
    ]


def test_normalize_all_codes_unreadable_is_unreadable():
    assert normalize(hand_output(["??", "XX"])).outcome == "unreadable"


def test_normalize_drops_questions_pointing_at_missing_cards():
    q_ok = LlmCardQuestionFields(kind="how_many", card_index=1, candidates=[], reason="Stacked tightly.")
    q_bad = LlmCardQuestionFields(kind="which_card", card_index=5, candidates=[], reason="?")
    reading = normalize(hand_output(SEVENS, questions=[q_ok, q_bad]))
    assert [q.card_index for q in reading.questions] == [1]


def test_normalize_needs_a_request_when_incomplete():
    reading = normalize(hand_output(SEVENS, complete=False))
    assert reading.complete is False and len(reading.photo_requests) == 1
    # A request means not complete, whatever the model said.
    assert normalize(hand_output(SEVENS, complete=True, photo_requests=["Glare."])).complete is False


def test_multi_photo_content_labels_photos():
    img = prepare_image(png_bytes())
    texts = [b["text"] for b in build_content([img, img]) if b["type"] == "text"]
    assert texts[:2] == ["Photo 1:", "Photo 2:"]
    assert "same player's rack" in texts[-1]


# ---- image prep ----


def heic_bytes(size: tuple[int, int] = (4032, 3024)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 0, 0)).save(buf, format="HEIF")
    return buf.getvalue()


def test_prepare_image_downscales_and_applies_exif_rotation():
    img = Image.new("RGB", (4000, 3000), (10, 10, 10))
    exif = img.getexif()
    exif[0x0112] = 6  # rotate 90° CW on display
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    prepared = prepare_image(buf.getvalue())
    assert prepared.media_type == "image/jpeg"
    assert (prepared.width, prepared.height) == (1932, 2576)  # rotated to portrait, long edge capped


def test_prepare_image_passes_small_images_through():
    raw = png_bytes()
    prepared = prepare_image(raw)
    assert prepared.data == raw and prepared.media_type == "image/png"


def test_prepare_image_converts_iphone_heic_to_jpeg():
    prepared = prepare_image(heic_bytes())
    assert prepared.media_type == "image/jpeg"
    assert prepared.data[:3] == b"\xff\xd8\xff"
    assert (prepared.width, prepared.height) == (2576, 1932)


async def test_hand_scan_accepts_heic_upload(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(hand_output(["KC"]))
    r = await client.post(URL, files=upload(heic_bytes(), "IMG_0001.HEIC", "image/heic"), headers=auth_headers)
    assert r.status_code == 201, r.text
    assert fake_llm.calls[0]["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"


def mpo_bytes() -> bytes:
    """A multi-picture JPEG like iPhones write: a main photo plus an extra frame."""
    main, extra = Image.new("RGB", (3000, 2000), (0, 90, 0)), Image.new("RGB", (200, 150), (0, 0, 0))
    buf = io.BytesIO()
    main.save(buf, format="MPO", save_all=True, append_images=[extra])
    return buf.getvalue()


def test_prepare_image_converts_mpo_to_plain_jpeg():
    prepared = prepare_image(mpo_bytes())
    assert prepared.media_type == "image/jpeg"
    reopened = Image.open(io.BytesIO(prepared.data))
    assert reopened.format == "JPEG" and getattr(reopened, "n_frames", 1) == 1
    assert (prepared.width, prepared.height) == (2576, 1717)  # main frame, long edge capped


async def test_hand_scan_accepts_mpo_upload(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(hand_output(["KC"]))
    r = await client.post(URL, files=upload(mpo_bytes(), "IMG_0002.JPG", "image/jpeg"), headers=auth_headers)
    assert r.status_code == 201, r.text


def test_prepare_image_converts_other_decodable_formats():
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), (0, 90, 0)).save(buf, format="TIFF")
    prepared = prepare_image(buf.getvalue())
    assert prepared.media_type == "image/jpeg" and prepared.data[:3] == b"\xff\xd8\xff"


async def test_sideways_photo_is_rotated_upright_and_read_again(fake_llm):
    from app.llm.client import LlmOptions
    from app.llm.identify_hand import identify_hand

    sideways = hand_output(["JH", "5H", "6S"], unsure=[1], tops=["left"])  # misread rotated 9 as 6
    upright = hand_output(["JH", "9S"], tops=["up"])
    fake_llm.responses = [fake_response(sideways), fake_response(upright)]
    img = prepare_image(png_bytes((400, 300)))  # landscape

    result = await identify_hand(fake_llm, [img], LlmOptions("claude-haiku-5-5", "medium", 1000))

    assert [c.rank for c in result.parsed.cards] == ["J", "9"]
    assert (result.input_tokens, result.output_tokens) == (3000, 400)  # both calls counted
    second = fake_llm.calls[1]["messages"][0]["content"][0]["source"]
    turned = Image.open(io.BytesIO(__import__("base64").b64decode(second["data"])))
    assert turned.size == (300, 400)  # cards' tops pointed left: turned a quarter clockwise


async def test_upright_photo_is_read_once(fake_llm):
    from app.llm.client import LlmOptions
    from app.llm.identify_hand import identify_hand

    fake_llm.response = fake_response(hand_output(["KS"]))
    await identify_hand(fake_llm, [prepare_image(png_bytes())], LlmOptions("claude-haiku-5-5", "medium", 1000))
    assert len(fake_llm.calls) == 1


async def test_hand_scan_takes_several_photos_in_one_read(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(hand_output(["KS", "QH"]))
    files = [("image", (f"r{i}.png", png_bytes(), "image/png")) for i in range(2)]
    r = await client.post(URL, files=files, headers=auth_headers)
    assert r.status_code == 201, r.text
    assert r.json()["photo_count"] == 2 and len(fake_llm.calls) == 1
