import asyncio

import pytest
from sqlalchemy import select, update

from app.db import get_sessionmaker
from app.models import CreditReason, User
from app.services import credits
from app.services.credits import InsufficientCreditsError
from tests.conftest import register


async def test_register_login_me(client):
    headers = await register(client, "Player@Example.com")
    me = (await client.get("/api/v1/me", headers=headers)).json()
    assert me["email"] == "player@example.com"
    assert me["credit_balance"] == 5  # signup bonus

    r = await client.post("/api/v1/auth/login", json={"email": "player@example.com", "password": "correct-horse"})
    assert r.status_code == 200 and r.json()["token_type"] == "bearer"


async def test_duplicate_email(client):
    await register(client)
    r = await client.post("/api/v1/auth/register", json={"email": "player@example.com", "password": "another-pass"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "email_taken"


async def test_bad_login_and_missing_token(client, auth_headers):
    r = await client.post("/api/v1/auth/login", json={"email": "player@example.com", "password": "wrong-password"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials"
    assert (await client.get("/api/v1/me")).status_code == 401
    assert (await client.get("/api/v1/me", headers={"Authorization": "Bearer junk"})).status_code == 401


async def test_credits_ledger_shows_signup_bonus(client, auth_headers):
    body = (await client.get("/api/v1/credits", headers=auth_headers)).json()
    assert body["balance"] == 5
    assert [(t["amount"], t["reason"], t["balance_after"]) for t in body["transactions"]] == [(5, "signup_bonus", 5)]


async def test_admin_grant(client, auth_headers):
    admin_headers = await register(client, "admin@example.com")
    payload = {"email": "player@example.com", "amount": 20}

    assert (await client.post("/api/v1/admin/credits/grant", json=payload, headers=auth_headers)).status_code == 403

    async with get_sessionmaker()() as s:
        await s.execute(update(User).where(User.email == "admin@example.com").values(is_admin=True))
        await s.commit()
    r = await client.post("/api/v1/admin/credits/grant", json=payload, headers=admin_headers)
    assert r.status_code == 200 and r.json()["balance"] == 25


async def test_concurrent_charges_never_overspend(client, auth_headers):
    async with get_sessionmaker()() as s:
        user_id = (await s.scalars(select(User.id))).one()

    async def try_charge() -> bool:
        async with get_sessionmaker()() as s:
            try:
                await credits.charge(s, user_id, 2)
                await s.commit()
                return True
            except InsufficientCreditsError:
                return False

    results = await asyncio.gather(*(try_charge() for _ in range(10)))
    assert sum(results) == 2  # 5 credits / 2 each
    async with get_sessionmaker()() as s:
        assert (await s.get(User, user_id)).credit_balance == 1


async def test_grant_rejects_nonpositive():
    async with get_sessionmaker()() as s:
        with pytest.raises(ValueError):
            await credits.grant(s, None, 0, CreditReason.ADMIN_GRANT)  # type: ignore[arg-type]
