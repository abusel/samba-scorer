"""Board scans: read the melds on the table from one or more photos.

POST /boards                    first photo -> creates the scan, charges once, returns the reading
POST /boards/{id}/photos        another photo -> re-reads all photos together, returns the merged reading
GET  /boards/{id}               latest reading

When a reading is incomplete (melds cut off or covered), status is "needs_more_photos" and
`missing_areas` tells the player where to take the next photo. At the photo cap the status
becomes "incomplete" and the remaining gaps are left for follow-up questions.
"""

import uuid
from typing import Annotated

import anthropic
from fastapi import APIRouter, Depends, File, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.uploads import read_image_upload
from app.config import Settings, get_settings
from app.deps import CurrentUser, SessionDep
from app.errors import AppError, ErrorResponse
from app.llm.client import LlmOptions, get_anthropic_client
from app.llm.identify_board import BoardReading, identify_board
from app.llm.images import PreparedImage
from app.models import BoardScan, BoardScanPhoto, BoardScanStatus, LlmJobKind, User
from app.schemas import BoardScanResponse
from app.services import jobs

router = APIRouter(tags=["boards"])

_OUTCOME_ERRORS = {
    "no_board": ("no_board_detected", "We couldn't find melds on a card table in this photo."),
    "unreadable": ("board_unreadable", "We found the table but couldn't read the melds."),
}
_ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "invalid_image / unsupported_image_type"},
    402: {"model": ErrorResponse, "description": "insufficient_credits"},
    404: {"model": ErrorResponse, "description": "board_scan_not_found"},
    409: {"model": ErrorResponse, "description": "board_scan_failed / photo_limit_reached / photo_upload_conflict"},
    413: {"model": ErrorResponse, "description": "image_too_large"},
    422: {"model": ErrorResponse, "description": "no_board_detected / board_unreadable / image_rejected"},
    502: {"model": ErrorResponse, "description": "llm_unavailable / llm_bad_output"},
}

SettingsDep = Annotated[Settings, Depends(get_settings)]
ClientDep = Annotated[anthropic.AsyncAnthropic, Depends(get_anthropic_client)]
ImageUpload = Annotated[UploadFile, File(description="Photo of the table showing the melds")]


@router.post(
    "/boards", response_model=BoardScanResponse, status_code=status.HTTP_201_CREATED, responses=_ERROR_RESPONSES
)
async def create_board_scan(
    user: CurrentUser, session: SessionDep, settings: SettingsDep, client: ClientDep, image: ImageUpload
) -> BoardScanResponse:
    prepared = await read_image_upload(image, settings)

    scan = BoardScan(user_id=user.id, status=BoardScanStatus.NEEDS_MORE_PHOTOS)
    session.add(scan)
    await session.flush()
    session.add(_photo_row(scan.id, 0, prepared))
    # The scan is charged once, on its first photo; later photos are free up to the cap.
    job = await jobs.start_job(
        session,
        user_id=user.id,
        kind=LlmJobKind.IDENTIFY_BOARD,
        model=settings.llm_model,
        input_meta={"photos": [prepared.meta()]},
        cost=settings.board_scan_credit_cost,
        board_scan_id=scan.id,
    )
    await session.commit()

    async def mark_failed() -> None:
        scan.status = BoardScanStatus.FAILED

    result = await jobs.run_job(
        session, job, identify_board(client, [prepared], LlmOptions.from_settings(settings)), cleanup=mark_failed
    )
    reading = result.parsed
    jobs.record_result(job, reading)
    if reading.outcome != "identified":
        code, message = _OUTCOME_ERRORS[reading.outcome]
        raise await jobs.fail_job(session, job, code, reading.notes or message, 422, cleanup=mark_failed)

    _apply_reading(scan, reading, photo_count=1, settings=settings)
    jobs.succeed_job(job)
    await session.commit()
    return await _response(session, user, scan, photo_count=1, settings=settings)


@router.post("/boards/{scan_id}/photos", response_model=BoardScanResponse, responses=_ERROR_RESPONSES)
async def add_board_photo(
    scan_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    client: ClientDep,
    image: ImageUpload,
) -> BoardScanResponse:
    scan = await _load_scan(session, user, scan_id)
    if scan.status == BoardScanStatus.FAILED:
        raise AppError(409, "board_scan_failed", "This scan's first photo couldn't be read; start a new scan.")
    existing = await _load_photos(session, scan.id)
    if len(existing) >= settings.board_scan_max_photos:
        raise AppError(
            409, "photo_limit_reached", f"A board scan can have at most {settings.board_scan_max_photos} photos."
        )

    prepared = await read_image_upload(image, settings)
    photos = [_to_prepared(p) for p in existing] + [prepared]
    new_photo = _photo_row(scan.id, len(existing), prepared)
    session.add(new_photo)
    job = await jobs.start_job(
        session,
        user_id=user.id,
        kind=LlmJobKind.IDENTIFY_BOARD,
        model=settings.llm_model,
        input_meta={"photos": [p.meta() for p in photos]},
        cost=0,
        board_scan_id=scan.id,
    )
    try:
        await session.commit()
    except IntegrityError as exc:  # another photo for this scan landed at the same position
        await session.rollback()
        raise AppError(409, "photo_upload_conflict", "Another photo is being added to this scan; try again.") from exc

    async def drop_photo() -> None:
        # A photo that couldn't be used is discarded; the scan keeps its previous reading.
        await session.delete(new_photo)

    result = await jobs.run_job(
        session, job, identify_board(client, photos, LlmOptions.from_settings(settings)), cleanup=drop_photo
    )
    reading = result.parsed
    jobs.record_result(job, reading)
    if reading.outcome != "identified":
        code, message = _OUTCOME_ERRORS[reading.outcome]
        raise await jobs.fail_job(session, job, code, reading.notes or message, 422, cleanup=drop_photo)

    _apply_reading(scan, reading, photo_count=len(photos), settings=settings)
    jobs.succeed_job(job)
    await session.commit()
    return await _response(session, user, scan, photo_count=len(photos), settings=settings)


@router.get("/boards/{scan_id}", response_model=BoardScanResponse, responses={404: _ERROR_RESPONSES[404]})
async def get_board_scan(
    scan_id: uuid.UUID, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> BoardScanResponse:
    scan = await _load_scan(session, user, scan_id)
    if scan.status == BoardScanStatus.FAILED or scan.result is None:
        raise AppError(409, "board_scan_failed", "This scan's first photo couldn't be read; start a new scan.")
    photo_count = len(await _load_photos(session, scan.id))
    return await _response(session, user, scan, photo_count=photo_count, settings=settings)


def _apply_reading(scan: BoardScan, reading: BoardReading, *, photo_count: int, settings: Settings) -> None:
    scan.result = reading.model_dump(mode="json")
    if reading.complete:
        scan.status = BoardScanStatus.COMPLETE
    elif photo_count < settings.board_scan_max_photos:
        scan.status = BoardScanStatus.NEEDS_MORE_PHOTOS
    else:
        scan.status = BoardScanStatus.INCOMPLETE


async def _response(
    session: AsyncSession, user: User, scan: BoardScan, *, photo_count: int, settings: Settings
) -> BoardScanResponse:
    await session.refresh(user)
    reading = BoardReading.model_validate(scan.result)
    return BoardScanResponse(
        scan_id=scan.id,
        status=scan.status,  # type: ignore[arg-type]
        photo_count=photo_count,
        max_photos=settings.board_scan_max_photos,
        can_add_photo=photo_count < settings.board_scan_max_photos,
        areas=reading.areas,
        missing_areas=reading.missing_areas,
        notes=reading.notes,
        credit_balance=user.credit_balance,
    )


async def _load_scan(session: AsyncSession, user: User, scan_id: uuid.UUID) -> BoardScan:
    scan = await session.get(BoardScan, scan_id)
    if scan is None or scan.user_id != user.id:
        raise AppError(404, "board_scan_not_found", "No board scan with that id.")
    return scan


async def _load_photos(session: AsyncSession, scan_id: uuid.UUID) -> list[BoardScanPhoto]:
    rows = await session.scalars(
        select(BoardScanPhoto).where(BoardScanPhoto.board_scan_id == scan_id).order_by(BoardScanPhoto.position)
    )
    return list(rows)


def _photo_row(scan_id: uuid.UUID, position: int, img: PreparedImage) -> BoardScanPhoto:
    return BoardScanPhoto(
        board_scan_id=scan_id,
        position=position,
        media_type=img.media_type,
        data=img.data,
        sha256=img.sha256,
        width=img.width,
        height=img.height,
        original_bytes=img.original_bytes,
    )


def _to_prepared(p: BoardScanPhoto) -> PreparedImage:
    return PreparedImage(
        media_type=p.media_type,
        data=p.data,
        sha256=p.sha256,
        width=p.width,
        height=p.height,
        original_bytes=p.original_bytes,
    )
