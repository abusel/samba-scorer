"""Board scans: read each team's open melds and scoring piles from one or more photos.

POST /boards                    first photo -> creates the scan, charges once, returns the reading
POST /boards/{id}/photos        another photo -> re-reads all photos together, returns the merged reading
GET  /boards/{id}               latest reading
GET  /boards/{id}/questions     follow-up questions for what photos can't show (no LLM call)
POST /boards/{id}/answers       answer some of them; returns the updated questions and board

Every photo says which team's seat it was taken from (`taken_from_team`), which is how the
model tells the teams apart. When a reading is incomplete (cards cut off or covered), status
is "needs_more_photos" and `photo_requests` says whose cards are missing and from which
team's side to take the next photo. At the photo cap the status becomes "incomplete" and the
remaining gaps are left for follow-up questions.
"""

import uuid
from typing import Annotated

import anthropic
from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.uploads import read_image_upload
from app.config import Settings, get_settings
from app.deps import CurrentUser, SessionDep
from app.errors import AppError, ErrorResponse
from app.llm.client import LlmOptions, get_anthropic_client
from app.llm.identify_board import BoardReading, PhotoRequest, TeamKey, identify_board
from app.llm.images import PreparedImage
from app.models import BoardScan, BoardScanPhoto, BoardScanStatus, LlmJobKind, User
from app.schemas import (
    BoardQuestionsResponse,
    BoardScanResponse,
    PhotoRequestOut,
    SubmitAnswersRequest,
    TeamBoardOut,
)
from app.services import jobs
from app.services.board_questions import apply_answers, build_questions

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
ImageUpload = Annotated[UploadFile, File(description="Photo of the table showing the melds and scoring piles")]
TakenFrom = Annotated[TeamKey, Form(description='Which team\'s seat the photo was taken from: "A" or "B"')]
TeamName = Annotated[str, Form(min_length=1, max_length=40)]


@router.post(
    "/boards", response_model=BoardScanResponse, status_code=status.HTTP_201_CREATED, responses=_ERROR_RESPONSES
)
async def create_board_scan(
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    client: ClientDep,
    image: ImageUpload,
    taken_from_team: TakenFrom,
    team_a_name: TeamName = "Team A",
    team_b_name: TeamName = "Team B",
) -> BoardScanResponse:
    prepared = await read_image_upload(image, settings)

    scan = BoardScan(
        user_id=user.id,
        status=BoardScanStatus.NEEDS_MORE_PHOTOS,
        team_names={"A": team_a_name.strip(), "B": team_b_name.strip()},
    )
    session.add(scan)
    await session.flush()
    session.add(_photo_row(scan.id, 0, prepared, taken_from_team))
    # The scan is charged once, on its first photo; later photos are free up to the cap.
    job = await jobs.start_job(
        session,
        user_id=user.id,
        kind=LlmJobKind.IDENTIFY_BOARD,
        model=settings.llm_model,
        input_meta={"photos": [{**prepared.meta(), "taken_from_team": taken_from_team}]},
        cost=settings.board_scan_credit_cost,
        board_scan_id=scan.id,
    )
    await session.commit()

    async def mark_failed() -> None:
        scan.status = BoardScanStatus.FAILED

    result = await jobs.run_job(
        session,
        job,
        identify_board(client, [(prepared, taken_from_team)], LlmOptions.from_settings(settings)),
        cleanup=mark_failed,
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
    taken_from_team: TakenFrom,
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
    photos = [(_to_prepared(p), p.taken_from_team) for p in existing] + [(prepared, taken_from_team)]
    new_photo = _photo_row(scan.id, len(existing), prepared, taken_from_team)
    session.add(new_photo)
    job = await jobs.start_job(
        session,
        user_id=user.id,
        kind=LlmJobKind.IDENTIFY_BOARD,
        model=settings.llm_model,
        input_meta={"photos": [{**p.meta(), "taken_from_team": team} for p, team in photos]},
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
    scan.answers = {}  # the new reading may number piles differently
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


@router.get(
    "/boards/{scan_id}/questions",
    response_model=BoardQuestionsResponse,
    responses={404: _ERROR_RESPONSES[404], 409: _ERROR_RESPONSES[409]},
)
async def get_board_questions(scan_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> BoardQuestionsResponse:
    scan, reading = await _load_readable_scan(session, user, scan_id)
    return _questions_response(scan, reading)


@router.post(
    "/boards/{scan_id}/answers",
    response_model=BoardQuestionsResponse,
    responses={
        404: _ERROR_RESPONSES[404],
        409: _ERROR_RESPONSES[409],
        422: {"model": ErrorResponse, "description": "unknown_question / invalid_answer"},
    },
)
async def submit_board_answers(
    scan_id: uuid.UUID, body: SubmitAnswersRequest, user: CurrentUser, session: SessionDep
) -> BoardQuestionsResponse:
    scan, reading = await _load_readable_scan(session, user, scan_id)
    scan.answers = apply_answers(reading, scan.team_names, scan.answers, body.answers)
    await session.commit()
    return _questions_response(scan, reading)


async def _load_readable_scan(session: AsyncSession, user: User, scan_id: uuid.UUID) -> tuple[BoardScan, BoardReading]:
    scan = await _load_scan(session, user, scan_id)
    if scan.status == BoardScanStatus.FAILED or scan.result is None:
        raise AppError(409, "board_scan_failed", "This scan's first photo couldn't be read; start a new scan.")
    return scan, BoardReading.model_validate(scan.result)


def _questions_response(scan: BoardScan, reading: BoardReading) -> BoardQuestionsResponse:
    qset = build_questions(reading, scan.team_names, scan.answers)
    return BoardQuestionsResponse(
        scan_id=scan.id,
        scan_status=scan.status,  # type: ignore[arg-type]
        questions=qset.questions,
        remaining=qset.remaining,
        board=qset.board,
    )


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
    names = scan.team_names
    return BoardScanResponse(
        scan_id=scan.id,
        status=scan.status,  # type: ignore[arg-type]
        photo_count=photo_count,
        max_photos=settings.board_scan_max_photos,
        can_add_photo=photo_count < settings.board_scan_max_photos,
        teams=[
            TeamBoardOut(key="A", name=names["A"], **reading.team_a.model_dump()),
            TeamBoardOut(key="B", name=names["B"], **reading.team_b.model_dump()),
        ],
        unassigned=reading.unassigned,
        photo_requests=[_photo_request_out(r, names) for r in reading.photo_requests],
        notes=reading.notes,
        credit_balance=user.credit_balance,
    )


_ZONE_TEXT = {
    "open_melds": "open melds",
    "scoring_piles": "scoring piles",
    "red_threes": "red-three pile",
    "table": "side of the table",
}


def _photo_request_out(r: PhotoRequest, names: dict[str, str]) -> PhotoRequestOut:
    team_name = names[r.team] if r.team else None
    from_name = names[r.shoot_from_team] if r.shoot_from_team else None
    if team_name:
        what = f"{team_name}'s {_ZONE_TEXT[r.zone]}"
    else:
        what = "the table" if r.zone == "table" else f"the {_ZONE_TEXT[r.zone]}"
    where = f" from {from_name}'s side of the table" if from_name else ""
    reason = r.reason.strip()
    if reason and reason[-1] not in ".!?":
        reason += "."
    message = f"{reason} Take another photo of {what}{where}.".strip()
    return PhotoRequestOut(**r.model_dump(), team_name=team_name, shoot_from_team_name=from_name, message=message)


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


def _photo_row(scan_id: uuid.UUID, position: int, img: PreparedImage, taken_from_team: str) -> BoardScanPhoto:
    return BoardScanPhoto(
        board_scan_id=scan_id,
        position=position,
        taken_from_team=taken_from_team,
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
