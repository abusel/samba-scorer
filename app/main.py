from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, boards, credits, games, hands, scores
from app.config import get_settings
from app.errors import AppError, app_error_handler


def create_app() -> FastAPI:
    app = FastAPI(title="Samba Scorer API", version="0.1.0")
    origins = get_settings().cors_origin_list
    if origins:  # e.g. the Vercel frontend calling the Railway API
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"], max_age=600)
    app.add_exception_handler(AppError, app_error_handler)
    for module in (auth, credits, hands, boards, scores, games):
        app.include_router(module.router, prefix="/api/v1")

    @app.get("/health", tags=["meta"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
