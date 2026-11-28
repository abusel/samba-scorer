import anthropic
import httpx
from sqlalchemy import select

from app.db import get_sessionmaker
from app.models import ScanFeedback
from tests.conftest import fake_response, png_bytes
from tests.test_identify_board import meld, output, start_scan
from tests.test_identify_hand import hand_output

NOTE = "The melds in the middle are canastas of queens, not sambas."


async def feedback_rows() -> list[ScanFeedback]:
    async with get_sessionmaker()() as s:
        return list(await s.scalars(select(ScanFeedback).order_by(ScanFeedback.created_at)))


async def test_board_feedback_rereads_with_the_note(client, auth_headers, fake_llm):
    wrong = output([meld("samba", ["QC", "KC"])])
    fake_llm.response = fake_response(wrong)
    scan_id = (await start_scan(client, auth_headers, team_a_name="Us")).json()["scan_id"]
    await client.post(f"/api/v1/boards/{scan_id}/answers", json={"answers": {"A.red_threes": 1}}, headers=auth_headers)

    fake_llm.response = fake_response(output([meld("canasta", ["QC", "QC", "QD"])]))
    r = await client.post(f"/api/v1/boards/{scan_id}/feedback", json={"note": NOTE}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["teams"][0]["open_melds"][0]["kind"] == "canasta"

    # The re-read saw the photo, its previous reading and the player's note.
    content = fake_llm.calls[-1]["messages"][0]["content"]
    assert sum(b["type"] == "image" for b in content) == 1
    last = content[-1]["text"]
    assert "Team A open melds: samba [QC KC]" in last
    assert f"<player_note>\n{NOTE}\n</player_note>" in last

    # Answers belonged to the old reading.
    qs = (await client.get(f"/api/v1/boards/{scan_id}/questions", headers=auth_headers)).json()["questions"]
    assert all(q["answer"] is None for q in qs)

    [fb] = await feedback_rows()
    assert fb.note == NOTE
    assert fb.reading_before["team_a"]["open_melds"][0]["kind"] == "samba"
    assert fb.reading_after["team_a"]["open_melds"][0]["kind"] == "canasta"


async def test_failed_reread_keeps_the_reading_and_the_note(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(output([meld("canasta", ["QC", "QD"])]))
    scan_id = (await start_scan(client, auth_headers)).json()["scan_id"]

    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    fake_llm.error = anthropic.InternalServerError("boom", response=httpx.Response(500, request=req), body=None)
    r = await client.post(f"/api/v1/boards/{scan_id}/feedback", json={"note": NOTE}, headers=auth_headers)
    assert r.status_code == 502

    fake_llm.error = None
    got = (await client.get(f"/api/v1/boards/{scan_id}", headers=auth_headers)).json()
    assert got["teams"][0]["open_melds"][0]["cards"][0]["rank"] == "Q"
    [fb] = await feedback_rows()
    assert fb.note == NOTE and fb.reading_after is None


async def test_feedback_limit(client, auth_headers, fake_llm, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "scan_feedback_max", 1)
    fake_llm.response = fake_response(output([meld("canasta", ["QC", "QD"])]))
    scan_id = (await start_scan(client, auth_headers)).json()["scan_id"]
    url = f"/api/v1/boards/{scan_id}/feedback"
    assert (await client.post(url, json={"note": NOTE}, headers=auth_headers)).status_code == 200
    r = await client.post(url, json={"note": NOTE}, headers=auth_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "feedback_limit"
    assert (await client.post(url, json={"note": "x"}, headers=auth_headers)).status_code == 422  # too short


async def test_hand_feedback(client, auth_headers, fake_llm):
    fake_llm.response = fake_response(hand_output(["JH", "6S"]))
    files = {"image": ("r.png", png_bytes(), "image/png")}
    scan_id = (await client.post("/api/v1/hands", files=files, headers=auth_headers)).json()["scan_id"]

    fake_llm.response = fake_response(hand_output(["JH", "9S"]))
    r = await client.post(
        f"/api/v1/hands/{scan_id}/feedback", json={"note": "That's a 9 of spades, not a 6."}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    assert [c["rank"] for c in r.json()["cards"]] == ["J", "9"]
    assert "Cards on the rack, left to right: JH 6S" in fake_llm.calls[-1]["messages"][0]["content"][-1]["text"]
