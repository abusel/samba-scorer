import io
import os
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://samba:samba@localhost:5440/samba_test"
)
os.environ["JWT_SECRET"] = "test-secret-" + "x" * 32
os.environ["SIGNUP_BONUS_CREDITS"] = "5"
os.environ["HAND_SCAN_CREDIT_COST"] = "1"
os.environ["BOARD_SCAN_CREDIT_COST"] = "2"
os.environ["BOARD_SCAN_MAX_PHOTOS"] = "3"

import httpx
import pytest
from PIL import Image
from sqlalchemy import text

from app.db import get_engine
from app.llm.client import get_anthropic_client
from app.main import app
from app.models import Base


@pytest.fixture(scope="session", autouse=True)
async def _schema() -> AsyncIterator[None]:
    engine = get_engine()
    async with engine.begin() as conn:
        # Start from an empty schema so tables from older model versions don't linger.
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _clean_tables() -> None:
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE users, credit_transactions, llm_jobs, scans, scan_photos, scores, games, scan_feedback"
                " CASCADE"
            )
        )


class FakeAnthropic:
    """Stands in for AsyncAnthropic; set `.response` or `.error` per test."""

    def __init__(self) -> None:
        self.response: Any = None
        # If set, calls answer with these in order (then fall back to `response`).
        self.responses: list[Any] = []
        self.error: Exception | None = None
        self.calls: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    async def _parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.responses.pop(0) if self.responses else self.response


def fake_response(parsed: Any, *, stop_reason: str = "end_turn", model: str = "claude-opus-5-5") -> Any:
    return SimpleNamespace(
        stop_reason=stop_reason,
        parsed_output=parsed,
        model=model,
        usage=SimpleNamespace(input_tokens=1500, output_tokens=200),
    )


@pytest.fixture
def fake_llm() -> AsyncIterator[FakeAnthropic]:
    fake = FakeAnthropic()
    app.dependency_overrides[get_anthropic_client] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_anthropic_client, None)


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def register(client: httpx.AsyncClient, email: str = "player@example.com") -> dict[str, str]:
    r = await client.post("/api/v1/auth/register", json={"email": email, "password": "correct-horse"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
async def auth_headers(client: httpx.AsyncClient) -> dict[str, str]:
    return await register(client)


def png_bytes(size: tuple[int, int] = (400, 300)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (0, 128, 0)).save(buf, format="PNG")
    return buf.getvalue()
