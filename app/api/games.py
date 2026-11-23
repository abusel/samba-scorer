"""Games: two teams of two playing rounds until the game's end rule is met.

POST  /games                      create (teams, players, starting scores, first dealer, end rule)
GET   /games                      the user's games, newest first
GET   /games/{id}                 one game with every round's totals
POST  /games/{id}/rounds          score the next round from a board scan and hand scans
GET   /games/{id}/rounds/{n}      a round's full breakdown
PATCH /games/{id}/rounds/{n}      change a round's scans or inputs (who went out, perfect
                                  cuts, super-samba round, adjustments)

Team keys "A" and "B" are the game's first and second team, matching board scans.
Players sit A1, B1, A2, B2 around the table and the deal passes left each round.
Round totals are recomputed from the scans on every read, so answering a scan's questions
updates the game.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.scores import HandRef, ScoreResponse, compute_score, load_score_scans, resolve_hand_refs
from app.deps import CurrentUser, SessionDep
from app.errors import AppError, ErrorResponse
from app.llm.identify_board import TeamKey
from app.models import Game, ScanKind, Score
from app.services import scans
from app.services.scoring import Adjustment, PerfectCut, RoundInputs

router = APIRouter(tags=["games"])

Name = Annotated[str, Field(min_length=1, max_length=40)]
MAX_ROUNDS = 20
# Initial-meld minimum by round (rounds after the 4th keep the last value).
INITIAL_MELD = [50, 90, 120, 150]


# ---- request / response models ----


class NewTeam(BaseModel):
    name: Name
    starting_score: int = Field(default=0, ge=-1_000_000, le=1_000_000)
    player_names: tuple[Name, Name]


class EndRule(BaseModel):
    type: Literal["rounds", "target"]
    rounds: int | None = Field(default=None, ge=1, le=MAX_ROUNDS)
    target: int | None = Field(default=None, ge=1, le=1_000_000)

    @model_validator(mode="after")
    def _matches_type(self) -> "EndRule":
        if self.type == "rounds" and self.rounds is None:
            raise ValueError("rounds is required when type is 'rounds'")
        if self.type == "target" and self.target is None:
            raise ValueError("target is required when type is 'target'")
        return self


class CreateGameRequest(BaseModel):
    teams: tuple[NewTeam, NewTeam]
    # Index into the seating order [A1, B1, A2, B2].
    first_dealer_index: int = Field(ge=0, le=3)
    end: EndRule


class PlayerOut(BaseModel):
    id: str
    name: str


class TeamOut(BaseModel):
    key: TeamKey
    name: str
    starting_score: int
    players: list[PlayerOut]
    score: int  # starting score + every round so far


class RoundSummary(BaseModel):
    number: int
    score_id: uuid.UUID
    dealer_id: str
    went_out_player_id: str | None
    perfect_cut_player_ids: list[str]
    super_samba_round: bool
    totals: dict[str, int]  # by team key
    complete: bool


class GameOut(BaseModel):
    id: uuid.UUID
    teams: list[TeamOut]
    seating: list[str]  # player ids clockwise: A1, B1, A2, B2
    first_dealer_id: str
    end: EndRule
    rounds: list[RoundSummary]
    next_round: int
    next_dealer_id: str
    next_initial_meld: int
    status: Literal["active", "finished"]
    leader: TeamKey | None  # None when tied
    created_at: str


class RoundHand(BaseModel):
    player_id: str
    scan_id: uuid.UUID


class RoundRequest(BaseModel):
    board_scan_id: uuid.UUID
    # Racks of the players still holding cards (not the player who went out).
    hands: list[RoundHand] = Field(default=[], max_length=4)
    went_out_player_id: str | None = None
    perfect_cut_player_ids: list[str] = Field(default=[], max_length=4)
    super_samba_round: bool = False
    adjustments: list[Adjustment] = []


class RoundUpdate(BaseModel):
    board_scan_id: uuid.UUID | None = None
    hands: list[RoundHand] | None = Field(default=None, max_length=4)
    went_out_player_id: str | None = None
    clear_went_out: bool = False  # set to unset who went out
    perfect_cut_player_ids: list[str] | None = Field(default=None, max_length=4)
    super_samba_round: bool | None = None
    adjustments: list[Adjustment] | None = None


class RoundOut(BaseModel):
    number: int
    dealer_id: str
    went_out_player_id: str | None
    perfect_cut_player_ids: list[str]
    hands: list[RoundHand]
    score: ScoreResponse
    game: GameOut


_RESPONSES = {
    404: {"model": ErrorResponse, "description": "game_not_found / round_not_found / scan_not_found"},
    409: {"model": ErrorResponse, "description": "scan_failed / game_finished / round_conflict"},
    422: {"model": ErrorResponse, "description": "unknown_player / duplicate_player"},
}


# ---- endpoints ----


@router.post("/games", response_model=GameOut, status_code=status.HTTP_201_CREATED)
async def create_game(body: CreateGameRequest, user: CurrentUser, session: SessionDep) -> GameOut:
    teams = [
        {
            "key": key,
            "name": t.name.strip(),
            "starting_score": t.starting_score,
            "players": [{"id": str(uuid.uuid4()), "name": n.strip()} for n in t.player_names],
        }
        for key, t in zip(("A", "B"), body.teams, strict=True)
    ]
    seats = _seating(teams)
    game = Game(
        user_id=user.id,
        teams=teams,
        first_dealer_id=seats[body.first_dealer_index],
        end_rule=body.end.model_dump(exclude_none=True),
    )
    session.add(game)
    await session.commit()
    await session.refresh(game)
    return await _game_out(session, user.id, game)


@router.get("/games", response_model=list[GameOut])
async def list_games(user: CurrentUser, session: SessionDep) -> list[GameOut]:
    games = await session.scalars(select(Game).where(Game.user_id == user.id).order_by(Game.created_at.desc()))
    return [await _game_out(session, user.id, g) for g in games]


@router.get("/games/{game_id}", response_model=GameOut, responses=_RESPONSES)
async def get_game(game_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> GameOut:
    return await _game_out(session, user.id, await _load_game(session, user.id, game_id))


@router.post(
    "/games/{game_id}/rounds", response_model=RoundOut, status_code=status.HTTP_201_CREATED, responses=_RESPONSES
)
async def create_round(game_id: uuid.UUID, body: RoundRequest, user: CurrentUser, session: SessionDep) -> RoundOut:
    game = await _load_game(session, user.id, game_id)
    out = await _game_out(session, user.id, game)
    if out.status == "finished":
        raise AppError(409, "game_finished", "This game is over; edit an existing round instead.")

    score = Score(user_id=user.id, game_id=game.id, round_number=out.next_round)
    await _apply_round(session, user.id, game, score, body)
    session.add(score)
    try:
        await session.commit()
    except IntegrityError as exc:  # two devices scored the same round at once
        await session.rollback()
        raise AppError(409, "round_conflict", "That round was just scored; reload the game.") from exc
    return await _round_out(session, user.id, game, score)


@router.get("/games/{game_id}/rounds/{number}", response_model=RoundOut, responses=_RESPONSES)
async def get_round(game_id: uuid.UUID, number: int, user: CurrentUser, session: SessionDep) -> RoundOut:
    game = await _load_game(session, user.id, game_id)
    return await _round_out(session, user.id, game, await _load_round(session, game, number))


@router.patch("/games/{game_id}/rounds/{number}", response_model=RoundOut, responses=_RESPONSES)
async def update_round(
    game_id: uuid.UUID, number: int, body: RoundUpdate, user: CurrentUser, session: SessionDep
) -> RoundOut:
    game = await _load_game(session, user.id, game_id)
    score = await _load_round(session, game, number)
    meta = score.round_meta
    inputs = RoundInputs.model_validate(score.inputs)
    merged = RoundRequest(
        board_scan_id=body.board_scan_id or score.board_scan_id,
        hands=body.hands
        if body.hands is not None
        else [RoundHand(player_id=h["player_id"], scan_id=h["scan_id"]) for h in score.hands],
        went_out_player_id=None if body.clear_went_out else (body.went_out_player_id or meta.get("went_out_player_id")),
        perfect_cut_player_ids=body.perfect_cut_player_ids
        if body.perfect_cut_player_ids is not None
        else meta.get("perfect_cut_player_ids", []),
        super_samba_round=inputs.super_samba_round if body.super_samba_round is None else body.super_samba_round,
        adjustments=inputs.adjustments if body.adjustments is None else body.adjustments,
    )
    await _apply_round(session, user.id, game, score, merged)
    await session.commit()
    return await _round_out(session, user.id, game, score)


# ---- helpers ----


async def _load_game(session: AsyncSession, user_id: uuid.UUID, game_id: uuid.UUID) -> Game:
    game = await session.get(Game, game_id)
    if game is None or game.user_id != user_id:
        raise AppError(404, "game_not_found", "No game with that id.")
    return game


async def _load_round(session: AsyncSession, game: Game, number: int) -> Score:
    score = await session.scalar(select(Score).where(Score.game_id == game.id, Score.round_number == number))
    if score is None:
        raise AppError(404, "round_not_found", f"Round {number} hasn't been scored yet.")
    return score


async def _rounds(session: AsyncSession, game: Game) -> list[Score]:
    return list(await session.scalars(select(Score).where(Score.game_id == game.id).order_by(Score.round_number)))


def _players(teams: list[dict]) -> dict[str, tuple[str, str]]:
    """player id -> (team key, name)"""
    return {p["id"]: (t["key"], p["name"]) for t in teams for p in t["players"]}


def _seating(teams: list[dict]) -> list[str]:
    a, b = teams
    return [a["players"][0]["id"], b["players"][0]["id"], a["players"][1]["id"], b["players"][1]["id"]]


def _dealer(game: Game, number: int) -> str:
    seats = _seating(game.teams)
    return seats[(seats.index(game.first_dealer_id) + number - 1) % len(seats)]


def _team_names(game: Game) -> dict[str, str]:
    return {t["key"]: t["name"] for t in game.teams}


async def _apply_round(session: AsyncSession, user_id: uuid.UUID, game: Game, score: Score, body: RoundRequest) -> None:
    """Validate a round's inputs against the game and store them on the score."""
    players = _players(game.teams)

    def team_of(player_id: str) -> str:
        if player_id not in players:
            raise AppError(422, "unknown_player", "That player isn't in this game.", {"player_id": player_id})
        return players[player_id][0]

    board = await scans.load_scan(session, user_id, body.board_scan_id, ScanKind.BOARD)
    if len({h.player_id for h in body.hands}) != len(body.hands):
        raise AppError(422, "duplicate_player", "A player's rack is listed twice.")
    if body.went_out_player_id and any(h.player_id == body.went_out_player_id for h in body.hands):
        raise AppError(422, "went_out_has_rack", "The player who went out has no cards left to photograph.")
    if len(set(body.perfect_cut_player_ids)) != len(body.perfect_cut_player_ids):
        raise AppError(422, "duplicate_player", "A player is listed twice for a perfect cut.")

    refs = [HandRef(scan_id=h.scan_id, team=team_of(h.player_id)) for h in body.hands]  # type: ignore[arg-type]
    resolved = await resolve_hand_refs(session, user_id, refs)
    went_out_team = team_of(body.went_out_player_id) if body.went_out_player_id else None
    cuts = [PerfectCut(team=team_of(pid), player=players[pid][1]) for pid in body.perfect_cut_player_ids]  # type: ignore[arg-type]

    score.board_scan_id = board.id
    score.hands = [
        {"scan_id": str(scan.id), "team": team, "player_id": h.player_id}
        for (scan, team), h in zip(resolved, body.hands, strict=True)
    ]
    score.inputs = RoundInputs(
        super_samba_round=body.super_samba_round,
        went_out=went_out_team,  # type: ignore[arg-type]
        perfect_cuts=cuts,
        adjustments=body.adjustments,
    ).model_dump(mode="json")
    score.round_meta = {
        "went_out_player_id": body.went_out_player_id,
        "perfect_cut_player_ids": body.perfect_cut_player_ids,
    }
    # Fail now (before saving) if a scan can't be scored, e.g. its first photo failed.
    compute_score(score, board, resolved, team_names=_team_names(game))


async def _compute_round(session: AsyncSession, user_id: uuid.UUID, game: Game, score: Score) -> ScoreResponse:
    board, hands = await load_score_scans(session, user_id, score)
    players = _players(game.teams)
    names = {uuid.UUID(h["scan_id"]): players[h["player_id"]][1] for h in score.hands if h.get("player_id") in players}
    return compute_score(score, board, hands, team_names=_team_names(game), player_names=names)


async def _game_out(session: AsyncSession, user_id: uuid.UUID, game: Game) -> GameOut:
    rounds = []
    totals = {t["key"]: t["starting_score"] for t in game.teams}
    for score in await _rounds(session, game):
        result = await _compute_round(session, user_id, game, score)
        round_totals = {t.key: t.total for t in result.teams}
        for key, pts in round_totals.items():
            totals[key] += pts
        rounds.append(
            RoundSummary(
                number=score.round_number or 0,
                score_id=score.id,
                dealer_id=_dealer(game, score.round_number or 1),
                went_out_player_id=score.round_meta.get("went_out_player_id"),
                perfect_cut_player_ids=score.round_meta.get("perfect_cut_player_ids", []),
                super_samba_round=result.round.super_samba_round,
                totals=round_totals,
                complete=result.complete,
            )
        )

    end = EndRule.model_validate(game.end_rule)
    finished = (
        len(rounds) >= (end.rounds or 0)
        if end.type == "rounds"
        else any(score >= (end.target or 0) for score in totals.values())
    )
    a, b = totals["A"], totals["B"]
    next_round = len(rounds) + 1
    return GameOut(
        id=game.id,
        teams=[
            TeamOut(
                key=t["key"],
                name=t["name"],
                starting_score=t["starting_score"],
                players=[PlayerOut(**p) for p in t["players"]],
                score=totals[t["key"]],
            )
            for t in game.teams
        ],
        seating=_seating(game.teams),
        first_dealer_id=game.first_dealer_id,
        end=end,
        rounds=rounds,
        next_round=next_round,
        next_dealer_id=_dealer(game, next_round),
        next_initial_meld=INITIAL_MELD[min(next_round, len(INITIAL_MELD)) - 1],
        status="finished" if finished else "active",
        leader=None if a == b else ("A" if a > b else "B"),
        created_at=game.created_at.isoformat(),
    )


async def _round_out(session: AsyncSession, user_id: uuid.UUID, game: Game, score: Score) -> RoundOut:
    return RoundOut(
        number=score.round_number or 0,
        dealer_id=_dealer(game, score.round_number or 1),
        went_out_player_id=score.round_meta.get("went_out_player_id"),
        perfect_cut_player_ids=score.round_meta.get("perfect_cut_player_ids", []),
        hands=[RoundHand(player_id=h["player_id"], scan_id=h["scan_id"]) for h in score.hands if "player_id" in h],
        score=await _compute_round(session, user_id, game, score),
        game=await _game_out(session, user_id, game),
    )
