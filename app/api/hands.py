"""Hand scans: read one player's rack from one or more photos.

POST /hands                    first photo -> creates the scan, charges once, returns the reading
POST /hands/{id}/photos        another photo (e.g. a close-up the model asked for) -> re-reads all photos
GET  /hands/{id}               latest reading
GET  /hands/{id}/questions     the model's questions about specific cards (no LLM call)
POST /hands/{id}/answers       answer them; returns the questions and the hand with answers applied
"""

import uuid
from typing import Annotated

import anthropic
from fastapi import APIRouter, Depends, File, Form, UploadFile, status

from app.api.uploads import read_image_uploads
from app.config import Settings, get_settings
from app.deps import CurrentUser, SessionDep
from app.errors import ErrorResponse
from app.llm.client import LlmOptions, get_anthropic_client
from app.llm.feedback import summarize_hand
from app.llm.identify_board import TeamKey
from app.llm.identify_hand import HandReading, identify_hand
from app.models import LlmJobKind, Scan, ScanKind
from app.schemas import FeedbackRequest, HandQuestionsResponse, HandScanResponse, SubmitAnswersRequest
from app.services import scans
from app.services.hand_questions import apply_hand_answers, build_hand_questions

router = APIRouter(tags=["hands"])

_ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "invalid_image"},
    402: {"model": ErrorResponse, "description": "insufficient_credits"},
    404: {"model": ErrorResponse, "description": "scan_not_found"},
    409: {"model": ErrorResponse, "description": "scan_failed / photo_limit_reached / photo_upload_conflict"},
    413: {"model": ErrorResponse, "description": "image_too_large"},
    422: {"model": ErrorResponse, "description": "no_rack_detected / hand_unreadable / image_rejected"},
    502: {"model": ErrorResponse, "description": "llm_unavailable / llm_bad_output"},
}
_QUESTION_RESPONSES = {
    404: _ERROR_RESPONSES[404],
    409: _ERROR_RESPONSES[409],
    422: {"model": ErrorResponse, "description": "unknown_question / invalid_answer"},
}

SettingsDep = Annotated[Settings, Depends(get_settings)]
ClientDep = Annotated[anthropic.AsyncAnthropic, Depends(get_anthropic_client)]
# One or more photos: repeat the "image" field to send several, read together in one go.
ImageUpload = Annotated[list[UploadFile], File(description="Photo(s) of one player's rack")]


def _spec(settings: Settings, client: anthropic.AsyncAnthropic) -> scans.ScanSpec:
    opts = LlmOptions.for_hand(settings)
    return scans.ScanSpec(
        kind=ScanKind.HAND,
        job_kind=LlmJobKind.IDENTIFY_HAND,
        model=settings.hand_llm_model,
        cost=settings.hand_scan_credit_cost,
        max_photos=settings.hand_scan_max_photos,
        outcome_errors={
            "no_rack": ("no_rack_detected", "We couldn't find a card rack in this photo."),
            "unreadable": ("hand_unreadable", "We found a rack but couldn't read the cards."),
        },
        read=lambda photos, correction: identify_hand(client, [img for img, _ in photos], opts, correction),
        summarize=summarize_hand,
        max_feedback=settings.scan_feedback_max,
    )


@router.post("/hands", response_model=HandScanResponse, status_code=status.HTTP_201_CREATED, responses=_ERROR_RESPONSES)
async def create_hand_scan(
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    client: ClientDep,
    image: ImageUpload,
    player_name: Annotated[str | None, Form(max_length=40)] = None,
    team: Annotated[TeamKey | None, Form()] = None,
) -> HandScanResponse:
    prepared = await read_image_uploads(image, settings)
    context = {k: v for k, v in {"player_name": player_name, "team": team}.items() if v}
    scan = await scans.create_scan(session, user.id, _spec(settings, client), prepared, context=context)
    await session.refresh(user)
    return _response(scan, photo_count=len(prepared), settings=settings, balance=user.credit_balance)


@router.post("/hands/{scan_id}/photos", response_model=HandScanResponse, responses=_ERROR_RESPONSES)
async def add_hand_photo(
    scan_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    client: ClientDep,
    image: ImageUpload,
) -> HandScanResponse:
    scan = await scans.load_scan(session, user.id, scan_id, ScanKind.HAND)
    prepared = await read_image_uploads(image, settings)
    count = await scans.add_photos(session, _spec(settings, client), scan, prepared)
    await session.refresh(user)
    return _response(scan, photo_count=count, settings=settings, balance=user.credit_balance)


@router.post("/hands/{scan_id}/feedback", response_model=HandScanResponse, responses=_ERROR_RESPONSES)
async def hand_feedback(
    scan_id: uuid.UUID,
    body: FeedbackRequest,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    client: ClientDep,
) -> HandScanResponse:
    """Re-read the rack with the player's note about what the reading got wrong."""
    scan = await scans.load_scan(session, user.id, scan_id, ScanKind.HAND)
    count = await scans.refine_scan(session, _spec(settings, client), scan, body.note.strip())
    await session.refresh(user)
    return _response(scan, photo_count=count, settings=settings, balance=user.credit_balance)


@router.get("/hands/{scan_id}", response_model=HandScanResponse, responses={404: _ERROR_RESPONSES[404]})
async def get_hand_scan(
    scan_id: uuid.UUID, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> HandScanResponse:
    scan = await scans.load_scan(session, user.id, scan_id, ScanKind.HAND)
    scans.require_reading(scan)
    count = await scans.count_photos(session, scan.id)
    return _response(scan, photo_count=count, settings=settings, balance=user.credit_balance)


@router.get("/hands/{scan_id}/questions", response_model=HandQuestionsResponse, responses=_QUESTION_RESPONSES)
async def get_hand_questions(scan_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> HandQuestionsResponse:
    scan = await scans.load_scan(session, user.id, scan_id, ScanKind.HAND)
    return _questions_response(scan, HandReading.model_validate(scans.require_reading(scan)))


@router.post("/hands/{scan_id}/answers", response_model=HandQuestionsResponse, responses=_QUESTION_RESPONSES)
async def submit_hand_answers(
    scan_id: uuid.UUID, body: SubmitAnswersRequest, user: CurrentUser, session: SessionDep
) -> HandQuestionsResponse:
    scan = await scans.load_scan(session, user.id, scan_id, ScanKind.HAND)
    reading = HandReading.model_validate(scans.require_reading(scan))
    scan.answers = apply_hand_answers(reading, scan.answers, body.answers)
    await session.commit()
    return _questions_response(scan, reading)


def _response(scan: Scan, *, photo_count: int, settings: Settings, balance: int) -> HandScanResponse:
    reading = HandReading.model_validate(scan.result)
    return HandScanResponse(
        scan_id=scan.id,
        status=scan.status,  # type: ignore[arg-type]
        photo_count=photo_count,
        max_photos=settings.hand_scan_max_photos,
        can_add_photo=photo_count < settings.hand_scan_max_photos,
        player_name=scan.context.get("player_name"),
        team=scan.context.get("team"),
        cards=reading.cards,
        card_count=len(reading.cards),
        low_confidence_count=sum(c.confidence == "low" for c in reading.cards),
        photo_requests=reading.photo_requests,
        questions_remaining=build_hand_questions(reading, scan.answers).remaining,
        notes=reading.notes,
        credit_balance=balance,
    )


def _questions_response(scan: Scan, reading: HandReading) -> HandQuestionsResponse:
    qset = build_hand_questions(reading, scan.answers)
    return HandQuestionsResponse(
        scan_id=scan.id,
        scan_status=scan.status,  # type: ignore[arg-type]
        questions=qset.questions,
        remaining=qset.remaining,
        hand=qset.hand,
    )
