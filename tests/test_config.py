import httpx

from app.config import Settings


def test_database_url_gets_the_asyncpg_driver():
    for raw in ("postgres://u:p@db.railway.internal:5432/railway", "postgresql://u:p@db.railway.internal:5432/railway"):
        s = Settings(database_url=raw, jwt_secret="x")
        assert s.database_url == "postgresql+asyncpg://u:p@db.railway.internal:5432/railway"
    already = "postgresql+asyncpg://u:p@localhost/db"
    assert Settings(database_url=already, jwt_secret="x").database_url == already


def test_cors_origins_list():
    s = Settings(cors_origins=" https://samba.vercel.app/ , https://example.com", jwt_secret="x")
    assert s.cors_origin_list == ["https://samba.vercel.app", "https://example.com"]
    assert Settings(jwt_secret="x").cors_origin_list == []


async def test_cors_allows_the_configured_frontend(monkeypatch):
    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setattr(get_settings(), "cors_origins", "https://samba.vercel.app")
    app = create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        ok = await c.options(
            "/api/v1/me",
            headers={"Origin": "https://samba.vercel.app", "Access-Control-Request-Method": "GET"},
        )
        assert ok.headers.get("access-control-allow-origin") == "https://samba.vercel.app"
        other = await c.get("/health", headers={"Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in other.headers
