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

from app.api.uploads import read_image_uploads
from app.config import Settings, get_settings
from app.deps import CurrentUser, SessionDep
from app.errors import ErrorResponse
from app.llm.client import LlmOptions, get_anthropic_client
from app.llm.feedback import summarize_board
from app.llm.identify_board import TEAM_TOKEN, BoardReading, PhotoRequest, TeamKey, identify_board
from app.models import LlmJobKind, Scan, ScanKind
from app.schemas import (
    BoardQuestionsResponse,
    BoardScanResponse,
    CorrectPilesRequest,
    FeedbackRequest,
    PhotoRequestOut,
    PileOut,
    ScoringSummary,
    SubmitAnswersRequest,
    TeamBoardOut,
)
from app.services import scans
from app.services.board_questions import ResolvedTeam, apply_answers, build_questions, correct_piles

router = APIRouter(tags=["boards"])

_ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "invalid_image"},
    402: {"model": ErrorResponse, "description": "insufficient_credits"},
    404: {"model": ErrorResponse, "description": "scan_not_found"},
    409: {"model": ErrorResponse, "description": "scan_failed / photo_limit_reached / photo_upload_conflict"},
    413: {"model": ErrorResponse, "description": "image_too_large"},
    422: {"model": ErrorResponse, "description": "no_board_detected / board_unreadable / image_rejected"},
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
ImageUpload = Annotated[list[UploadFile], File(description="Photo(s) of the table: melds and scoring piles")]
TakenFrom = Annotated[TeamKey, Form(description='Which team\'s seat the photo was taken from: "A" or "B"')]
TeamName = Annotated[str, Form(min_length=1, max_length=40)]


def _spec(settings: Settings, client: anthropic.AsyncAnthropic) -> scans.ScanSpec:
    opts = LlmOptions.for_board(settings)
    return scans.ScanSpec(
        kind=ScanKind.BOARD,
        job_kind=LlmJobKind.IDENTIFY_BOARD,
        model=settings.board_llm_model,
        cost=settings.board_scan_credit_cost,
        max_photos=settings.board_scan_max_photos,
        outcome_errors={
            "no_board": ("no_board_detected", "We couldn't find melds on a card table in this photo."),
            "unreadable": ("board_unreadable", "We found the table but couldn't read the melds."),
        },
        read=lambda photos, correction: identify_board(client, photos, opts, correction),  # type: ignore[arg-type]
        summarize=summarize_board,
        max_feedback=settings.scan_feedback_max,
    )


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
    prepared = await read_image_uploads(image, settings)
    scan = await scans.create_scan(
        session,
        user.id,
        _spec(settings, client),
        prepared,
        taken_from_team=taken_from_team,
        team_names={"A": team_a_name.strip(), "B": team_b_name.strip()},
    )
    await session.refresh(user)
    return _response(scan, photo_count=len(prepared), settings=settings, balance=user.credit_balance)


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
    scan = await scans.load_scan(session, user.id, scan_id, ScanKind.BOARD)
    prepared = await read_image_uploads(image, settings)
    count = await scans.add_photos(session, _spec(settings, client), scan, prepared, taken_from_team=taken_from_team)
    await session.refresh(user)
    return _response(scan, photo_count=count, settings=settings, balance=user.credit_balance)


@router.post("/boards/{scan_id}/feedback", response_model=BoardScanResponse, responses=_ERROR_RESPONSES)
async def board_feedback(
    scan_id: uuid.UUID,
    body: FeedbackRequest,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    client: ClientDep,
) -> BoardScanResponse:
    """Re-read the table with the player's note about what the reading got wrong."""
    scan = await scans.load_scan(session, user.id, scan_id, ScanKind.BOARD)
    count = await scans.refine_scan(session, _spec(settings, client), scan, body.note.strip())
    await session.refresh(user)
    return _response(scan, photo_count=count, settings=settings, balance=user.credit_balance)


@router.get("/boards/{scan_id}", response_model=BoardScanResponse, responses={404: _ERROR_RESPONSES[404]})
async def get_board_scan(
    scan_id: uuid.UUID, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> BoardScanResponse:
    scan = await scans.load_scan(session, user.id, scan_id, ScanKind.BOARD)
    scans.require_reading(scan)
    count = await scans.count_photos(session, scan.id)
    return _response(scan, photo_count=count, settings=settings, balance=user.credit_balance)


@router.get("/boards/{scan_id}/questions", response_model=BoardQuestionsResponse, responses=_QUESTION_RESPONSES)
async def get_board_questions(scan_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> BoardQuestionsResponse:
    scan = await scans.load_scan(session, user.id, scan_id, ScanKind.BOARD)
    return _questions_response(scan, BoardReading.model_validate(scans.require_reading(scan)))


@router.post("/boards/{scan_id}/answers", response_model=BoardQuestionsResponse, responses=_QUESTION_RESPONSES)
async def submit_board_answers(
    scan_id: uuid.UUID, body: SubmitAnswersRequest, user: CurrentUser, session: SessionDep
) -> BoardQuestionsResponse:
    scan = await scans.load_scan(session, user.id, scan_id, ScanKind.BOARD)
    reading = BoardReading.model_validate(scans.require_reading(scan))
    scan.answers = apply_answers(reading, _names(scan), scan.answers, body.answers)
    await session.commit()
    return _questions_response(scan, reading)


@router.put("/boards/{scan_id}/piles", response_model=BoardScanResponse, responses=_QUESTION_RESPONSES)
async def correct_board_piles(
    scan_id: uuid.UUID, body: CorrectPilesRequest, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> BoardScanResponse:
    """Correct the kind of scoring piles the photo reading got wrong."""
    scan = await scans.load_scan(session, user.id, scan_id, ScanKind.BOARD)
    reading = BoardReading.model_validate(scans.require_reading(scan))
    scan.answers = correct_piles(reading, _names(scan), scan.answers, dict(body.kinds))
    await session.commit()
    count = await scans.count_photos(session, scan.id)
    return _response(scan, photo_count=count, settings=settings, balance=user.credit_balance)


_COUNT_KEYS = ("sevens", "wild", "samba", "clean", "dirty", "unknown")


def _scoring_summary(team: ResolvedTeam, reading: BoardReading) -> ScoringSummary:
    piles = [
        PileOut(ref=p.ref, category=p.category, top_card=p.top_card, cut_off=p.cut_off, corrected=p.corrected)
        for p in team.scoring_piles
    ]
    counts = {k: 0 for k in _COUNT_KEYS}
    for p in piles:
        counts[p.category or "unknown"] += 1
    cards = reading.owner_cards(team.key)
    return ScoringSummary(
        key=team.key,
        name=team.name,
        counts=counts,
        red_three_pile=bool(cards and cards.red_three_pile),
        piles=piles,
    )


def _names(scan: Scan) -> dict[str, str]:
    return scan.team_names or {"A": "Team A", "B": "Team B"}


def _questions_response(scan: Scan, reading: BoardReading) -> BoardQuestionsResponse:
    qset = build_questions(reading, _names(scan), scan.answers)
    return BoardQuestionsResponse(
        scan_id=scan.id,
        scan_status=scan.status,  # type: ignore[arg-type]
        questions=qset.questions,
        remaining=qset.remaining,
        board=qset.board,
    )


def _response(scan: Scan, *, photo_count: int, settings: Settings, balance: int) -> BoardScanResponse:
    reading = BoardReading.model_validate(scan.result)
    names = _names(scan)
    qset = build_questions(reading, names, scan.answers)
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
        layout_issues=[_with_team_names(i, names) for i in reading.layout_issues],
        questions_remaining=qset.remaining,
        scoring=[_scoring_summary(t, reading) for t in qset.board.teams],
        notes=reading.notes,
        credit_balance=balance,
    )


def _with_team_names(text: str, names: dict[str, str]) -> str:
    for key, name in names.items():
        text = text.replace(TEAM_TOKEN % key, name)
    return text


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
