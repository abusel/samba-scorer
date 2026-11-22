import io

import anthropic
import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from app.db import get_sessionmaker
from app.llm.card_schema import LlmCard
from app.llm.identify_hand import IdentifyHandLlmOutput
from app.llm.images import prepare_image
from app.models import LlmJob
from tests.conftest import fake_response, png_bytes

URL = "/api/v1/hands/identify"


def upload(data: bytes | None = None, name: str = "rack.png", ctype: str = "image/png"):
    return {"image": (name, data if data is not None else png_bytes(), ctype)}


async def balance(client, headers) -> int:
    return (await client.get("/api/v1/me", headers=headers)).json()["credit_balance"]


async def jobs() -> list[LlmJob]:
    async with get_sessionmaker()() as s:
        return list(await s.scalars(select(LlmJob)))


async def test_identified_hand(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(
        IdentifyHandLlmOutput(
            outcome="identified",
            cards=[
                LlmCard(rank="7", suit="hearts", confidence="high"),
                LlmCard(rank="7", suit="hearts", confidence="high"),  # six decks: duplicates are real
                LlmCard(rank="JOKER", suit="spades", confidence="high"),  # model mistake: joker suit is dropped
                LlmCard(rank="3", suit="diamonds", confidence="low"),
            ],
            notes="The rightmost card is partly covered.",
        )
    )
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["card_count"] == 4 and body["low_confidence_count"] == 1
    assert body["cards"][2] == {"rank": "JOKER", "suit": None, "confidence": "high"}
    assert body["credits_charged"] == 1 and body["credit_balance"] == 4

    call = fake_llm.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["fallbacks"] == "default"
    assert call["messages"][0]["content"][0]["source"]["media_type"] == "image/png"

    [job] = await jobs()
    assert job.status == "succeeded" and job.input_tokens == 1500 and len(job.result["cards"]) == 4


@pytest.mark.parametrize(("outcome", "code"), [("no_rack", "no_rack_detected"), ("unreadable", "hand_unreadable")])
async def test_no_hand_is_error_and_refunded(client, auth_headers, fake_llm, outcome, code):
    fake_llm.response = fake_response(IdentifyHandLlmOutput(outcome=outcome, cards=[], notes="Retake closer."))
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == code and err["message"] == "Retake closer." and "job_id" in err["details"]
    assert await balance(client, auth_headers) == 5  # charged then refunded
    [job] = await jobs()
    assert job.status == "failed" and job.error_code == code and job.credits_charged == 0


async def test_identified_with_zero_cards_is_unreadable(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(IdentifyHandLlmOutput(outcome="identified", cards=[], notes=None))
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "hand_unreadable"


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

    monkeypatch.setattr(get_settings(), "identify_hand_credit_cost", 50)
    r = await client.post(URL, files=upload(), headers=auth_headers)
    assert r.status_code == 402 and r.json()["error"]["code"] == "insufficient_credits"
    assert fake_llm.calls == [] and await jobs() == []


async def test_requires_auth(client, fake_llm):
    assert (await client.post(URL, files=upload())).status_code == 401


async def test_invalid_image(client, auth_headers, fake_llm):
    r = await client.post(URL, files=upload(b"not an image", "x.png"), headers=auth_headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_image"
    assert fake_llm.calls == []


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


def heic_bytes(size: tuple[int, int] = (4032, 3024)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 0, 0)).save(buf, format="HEIF")
    return buf.getvalue()


def test_prepare_image_converts_iphone_heic_to_jpeg():
    prepared = prepare_image(heic_bytes())
    assert prepared.media_type == "image/jpeg"
    assert prepared.data[:3] == b"\xff\xd8\xff"
    assert (prepared.width, prepared.height) == (2576, 1932)


async def test_identify_accepts_heic_upload(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(
        IdentifyHandLlmOutput(
            outcome="identified", cards=[LlmCard(rank="K", suit="clubs", confidence="high")], notes=None
        )
    )
    r = await client.post(URL, files=upload(heic_bytes(), "IMG_0001.HEIC", "image/heic"), headers=auth_headers)
    assert r.status_code == 200, r.text
    assert fake_llm.calls[0]["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"
