"""Request/response models for the HTTP API."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.llm.card_schema import ReadCard
from app.llm.identify_board import PhotoRequest, TeamCards, TeamKey, UnassignedCards
from app.services.board_questions import ResolvedBoard
from app.services.hand_questions import ResolvedHand
from app.services.questions import AnswerValue, Question


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    is_admin: bool
    credit_balance: int
    created_at: datetime


class CreditTransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    amount: int
    balance_after: int
    reason: str
    llm_job_id: uuid.UUID | None
    note: str | None
    created_at: datetime


class CreditsOut(BaseModel):
    balance: int
    transactions: list[CreditTransactionOut]


class AdminGrantRequest(BaseModel):
    email: EmailStr
    amount: int = Field(gt=0, le=1_000_000)
    note: str | None = Field(default=None, max_length=500)


class AdminGrantResponse(BaseModel):
    user_id: uuid.UUID
    balance: int


ScanStatusOut = Literal["complete", "needs_more_photos", "incomplete"]


class FeedbackRequest(BaseModel):
    # What the reading got wrong, in the player's words, e.g. "The middle melds are
    # canastas of queens and sixes, not sambas."
    note: str = Field(min_length=3, max_length=1000)


class SubmitAnswersRequest(BaseModel):
    # question id -> answer; null clears an answer.
    answers: dict[str, AnswerValue | None] = Field(min_length=1)


# ---- Hand scans ----


class HandScanResponse(BaseModel):
    scan_id: uuid.UUID
    status: ScanStatusOut
    photo_count: int
    max_photos: int
    can_add_photo: bool
    player_name: str | None
    team: TeamKey | None
    cards: list[ReadCard]  # as read; GET /hands/{id}/questions has them with answers applied
    card_count: int
    low_confidence_count: int
    # When status isn't "complete": what's unclear and how to take the next photo.
    photo_requests: list[str]
    questions_remaining: int
    notes: str | None
    credit_balance: int


class HandQuestionsResponse(BaseModel):
    scan_id: uuid.UUID
    scan_status: ScanStatusOut
    questions: list[Question]
    remaining: int
    # The hand with answers applied.
    hand: ResolvedHand


# ---- Board scans ----


class TeamBoardOut(TeamCards):
    key: TeamKey
    name: str


class PhotoRequestOut(PhotoRequest):
    team_name: str | None
    shoot_from_team_name: str | None
    # Ready to show the player, e.g. "The piles along the bottom edge are cut off.
    # Take another photo of Us's scoring piles from Us's side of the table."
    message: str


PileKind = Literal["samba", "sevens", "wild", "clean", "dirty"]


class PileOut(BaseModel):
    ref: str  # e.g. "A.p0"; used to correct its kind
    category: Literal["samba", "sevens", "wild", "clean", "dirty", "unknown"] | None
    top_card: ReadCard | None
    cut_off: bool
    corrected: bool  # the player changed the kind the photo reading gave it


class ScoringSummary(BaseModel):
    """A team's closed piles at a glance, so a misread is easy to spot and fix."""

    key: TeamKey
    name: str
    # sevens, wild, samba, clean, dirty, unknown (not yet identified)
    counts: dict[str, int]
    red_three_pile: bool
    piles: list[PileOut]


class CorrectPilesRequest(BaseModel):
    # pile ref -> its kind, e.g. {"A.p0": "clean"}
    kinds: dict[str, PileKind] = Field(min_length=1)


class BoardScanResponse(BaseModel):
    scan_id: uuid.UUID
    status: ScanStatusOut
    photo_count: int
    max_photos: int
    can_add_photo: bool
    teams: list[TeamBoardOut]
    # Cards the model couldn't attribute to a team; a question asks whose they are.
    unassigned: list[UnassignedCards]
    # When status isn't "complete": what's missing and where to take the next photo.
    photo_requests: list[PhotoRequestOut]
    # Scoring areas that don't follow the table's layout (e.g. a black-topped clean pile).
    layout_issues: list[str]
    # Each team's closed piles by kind, with the player's corrections applied.
    scoring: list[ScoringSummary]
    questions_remaining: int
    notes: str | None
    credit_balance: int


class BoardQuestionsResponse(BaseModel):
    scan_id: uuid.UUID
    scan_status: ScanStatusOut
    # Every question for this board, answered or not; `answer` holds the current answer.
    questions: list[Question]
    remaining: int
    # The board with everything known so far filled in; scoring reads this.
    board: ResolvedBoard
