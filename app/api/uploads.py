from fastapi import UploadFile
from fastapi.concurrency import run_in_threadpool

from app.config import Settings
from app.errors import AppError
from app.llm.images import PreparedImage, prepare_image


async def read_image_upload(upload: UploadFile, settings: Settings) -> PreparedImage:
    raw = await upload.read(settings.max_upload_bytes + 1)
    if len(raw) > settings.max_upload_bytes:
        raise AppError(413, "image_too_large", f"Images must be at most {settings.max_upload_bytes // 1_000_000} MB.")
    return await run_in_threadpool(prepare_image, raw)


async def read_image_uploads(uploads: list[UploadFile], settings: Settings) -> list[PreparedImage]:
    """Several photos sent together (the same form field repeated)."""
    return [await read_image_upload(u, settings) for u in uploads]
