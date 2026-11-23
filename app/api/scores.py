"""Scores: one scored round from a board scan plus the players' hand scans.

POST  /scores           link a board scan, hand scans and round inputs; returns the breakdown
GET   /scores/{id}      the breakdown, recomputed from the scans' current answers
PATCH /scores/{id}      replace hands and/or round inputs (who went out, perfect cut,
                        super-samba round, manual adjustments); returns the new breakdown

No LLM calls. A score is `complete` once nothing it depends on is unknown; until then
`missing` says what's left (usually unanswered questions on the scans).
"""

import uuid

from fastapi import APIRouter, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import CurrentUser, SessionDep
from app.errors import AppError, ErrorResponse
from app.llm.identify_board import BoardReading, TeamKey
from app.llm.identify_hand import HandReading
from app.models import Scan, ScanKind, Score
from app.services import scans
from app.services.board_questions import build_questions
from app.services.hand_questions import build_hand_questions
from app.services.scoring import RoundInputs, ScoredHand, TeamScore, score_round

router = APIRouter(tags=["scores"])

MAX_HANDS = 4


class HandRef(BaseModel):
    scan_id: uuid.UUID
    # Defaults to the team given when the hand scan was created.
    team: TeamKey | None = None


class CreateScoreRequest(BaseModel):
    board_scan_id: uuid.UUID
    # The racks of players who still hold cards; the player who went out has none.
    hands: list[HandRef] = Field(default=[], max_length=MAX_HANDS)
    round: RoundInputs = RoundInputs()


class UpdateScoreRequest(BaseModel):
    hands: list[HandRef] | None = Field(default=None, max_length=MAX_HANDS)
    round: RoundInputs | None = None


class ScoreHandOut(BaseModel):
    scan_id: uuid.UUID
    team: TeamKey
    player_name: str | None


class ScoreResponse(BaseModel):
    score_id: uuid.UUID
    board_scan_id: uuid.UUID
    hands: list[ScoreHandOut]
    round: RoundInputs
    teams: list[TeamScore]
    complete: bool
    missing: list[str]
    warnings: list[str]


_RESPONSES = {
    404: {"model": ErrorResponse, "description": "scan_not_found / score_not_found"},
    409: {"model": ErrorResponse, "description": "scan_failed"},
    422: {"model": ErrorResponse, "description": "hand_team_required / duplicate_hand"},
}


@router.post("/scores", response_model=ScoreResponse, status_code=status.HTTP_201_CREATED, responses=_RESPONSES)
async def create_score(body: CreateScoreRequest, user: CurrentUser, session: SessionDep) -> ScoreResponse:
    board = await scans.load_scan(session, user.id, body.board_scan_id, ScanKind.BOARD)
    hands = await resolve_hand_refs(session, user.id, body.hands)
    score = Score(
        user_id=user.id,
        board_scan_id=board.id,
        hands=[{"scan_id": str(s.id), "team": team} for s, team in hands],
        inputs=body.round.model_dump(mode="json"),
    )
    response = compute_score(score, board, hands)  # validates the scans are readable before saving
    session.add(score)
    await session.commit()
    response.score_id = score.id
    return response


@router.get("/scores/{score_id}", response_model=ScoreResponse, responses=_RESPONSES)
async def get_score(score_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> ScoreResponse:
    score = await _load_score(session, user.id, score_id)
    board, hands = await load_score_scans(session, user.id, score)
    return compute_score(score, board, hands)


@router.patch("/scores/{score_id}", response_model=ScoreResponse, responses=_RESPONSES)
async def update_score(
    score_id: uuid.UUID, body: UpdateScoreRequest, user: CurrentUser, session: SessionDep
) -> ScoreResponse:
    score = await _load_score(session, user.id, score_id)
    if body.hands is not None:
        hands = await resolve_hand_refs(session, user.id, body.hands)
        score.hands = [{"scan_id": str(s.id), "team": team} for s, team in hands]
    if body.round is not None:
        score.inputs = body.round.model_dump(mode="json")
    board, hands = await load_score_scans(session, user.id, score)
    response = compute_score(score, board, hands)
    await session.commit()
    return response


async def _load_score(session: AsyncSession, user_id: uuid.UUID, score_id: uuid.UUID) -> Score:
    score = await session.get(Score, score_id)
    if score is None or score.user_id != user_id:
        raise AppError(404, "score_not_found", "No score with that id.")
    return score


async def resolve_hand_refs(session: AsyncSession, user_id: uuid.UUID, refs: list[HandRef]) -> list[tuple[Scan, str]]:
    seen: set[uuid.UUID] = set()
    out = []
    for ref in refs:
        if ref.scan_id in seen:
            raise AppError(422, "duplicate_hand", "The same hand scan is listed twice.", {"scan_id": str(ref.scan_id)})
        seen.add(ref.scan_id)
        scan = await scans.load_scan(session, user_id, ref.scan_id, ScanKind.HAND)
        team = ref.team or scan.context.get("team")
        if team not in ("A", "B"):
            raise AppError(
                422,
                "hand_team_required",
                'Say which team this hand belongs to (team "A" or "B").',
                {"scan_id": str(scan.id)},
            )
        out.append((scan, team))
    return out


async def load_score_scans(
    session: AsyncSession, user_id: uuid.UUID, score: Score
) -> tuple[Scan, list[tuple[Scan, str]]]:
    board = await scans.load_scan(session, user_id, score.board_scan_id, ScanKind.BOARD)
    hands = []
    for h in score.hands:
        scan = await scans.load_scan(session, user_id, uuid.UUID(h["scan_id"]), ScanKind.HAND)
        hands.append((scan, h["team"]))
    return board, hands


def compute_score(
    score: Score,
    board_scan: Scan,
    hands: list[tuple[Scan, str]],
    *,
    team_names: dict[str, str] | None = None,
    player_names: dict[uuid.UUID, str] | None = None,
) -> ScoreResponse:
    """Score a round from the scans' current readings and answers.

    `team_names` / `player_names` (by hand scan id) override the names stored on the scans,
    e.g. a game's own team and player names.
    """
    names = team_names or board_scan.team_names or {"A": "Team A", "B": "Team B"}
    reading = BoardReading.model_validate(scans.require_reading(board_scan))
    board = build_questions(reading, names, board_scan.answers).board

    scored_hands = []
    hands_out = []
    for i, (scan, team) in enumerate(hands, start=1):
        hand_reading = HandReading.model_validate(scans.require_reading(scan))
        player = (player_names or {}).get(scan.id) or scan.context.get("player_name")
        scored_hands.append(
            ScoredHand(
                team=team,  # type: ignore[arg-type]
                label=player or f"player {i}",
                hand=build_hand_questions(hand_reading, scan.answers).hand,
            )
        )
        hands_out.append(ScoreHandOut(scan_id=scan.id, team=team, player_name=player))  # type: ignore[arg-type]

    inputs = RoundInputs.model_validate(score.inputs)
    result = score_round(board, scored_hands, inputs)
    return ScoreResponse(
        score_id=score.id or uuid.uuid4(),
        board_scan_id=board_scan.id,
        hands=hands_out,
        round=inputs,
        teams=result.teams,
        complete=result.complete,
        missing=result.missing,
        warnings=result.warnings,
    )
