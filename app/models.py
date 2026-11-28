"""SQLAlchemy ORM models.

Enum-like columns are stored as plain strings (not Postgres enums) so adding a
value never needs a type migration.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    LargeBinary,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class CreditReason(StrEnum):
    SIGNUP_BONUS = "signup_bonus"
    ADMIN_GRANT = "admin_grant"
    PURCHASE = "purchase"
    CHARGE = "charge"
    REFUND = "refund"


class LlmJobKind(StrEnum):
    IDENTIFY_HAND = "identify_hand"
    IDENTIFY_BOARD = "identify_board"


class LlmJobStatus(StrEnum):
    PENDING = "pending"  # reserved for when a worker picks jobs off a queue
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ScanKind(StrEnum):
    HAND = "hand"
    BOARD = "board"


class ScanStatus(StrEnum):
    COMPLETE = "complete"  # everything was readable (questions may still remain)
    NEEDS_MORE_PHOTOS = "needs_more_photos"  # something is cut off; the client should add a photo
    INCOMPLETE = "incomplete"  # photo cap reached with gaps left; follow-up questions fill them
    FAILED = "failed"  # the first photo couldn't be read at all; nothing to build on


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("credit_balance >= 0", name="credit_balance_nonneg"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(default=False, server_default="false")
    # Denormalized running balance; credit_transactions is the source-of-truth ledger.
    credit_balance: Mapped[int] = mapped_column(default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CreditTransaction(Base):
    __tablename__ = "credit_transactions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    amount: Mapped[int]  # signed: positive adds credits, negative spends them
    balance_after: Mapped[int]
    reason: Mapped[str] = mapped_column(String(32))
    llm_job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("llm_jobs.id", ondelete="SET NULL"), index=True)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LlmJob(Base):
    """One LLM task. Run inline by the API today; shaped so a queue worker can own it later."""

    __tablename__ = "llm_jobs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    model: Mapped[str | None] = mapped_column(String(64))
    input_meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    credits_charged: Mapped[int] = mapped_column(default=0, server_default="0")
    scan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("scans.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Scan(Base):
    """A reading built up from one or more photos: one player's rack (hand) or the table (board).

    The latest merged reading lives in `result`; follow-up answers in `answers`.
    """

    __tablename__ = "scans"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(32))
    # Board scans: display names for the two teams, keyed "A" and "B".
    team_names: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    # Kind-specific labels, e.g. a hand scan's player name and team.
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # Latest merged reading across all photos (HandReading / BoardReading JSON).
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Answers to the follow-up questions, keyed by question id. Reset when a photo is added,
    # since a new reading can renumber cards, melds and piles.
    answers: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ScanPhoto(Base):
    """A normalized (rotated, resized, JPEG/PNG) photo, kept so later photos can be read together with it.

    Stored in Postgres for now; move to object storage when a worker takes over the LLM calls.
    """

    __tablename__ = "scan_photos"
    __table_args__ = (UniqueConstraint("scan_id", "position", name="scan_photos_scan_position"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    scan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scans.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]  # 0-based order the photos were taken in
    # Board photos: which team's seat the photo was taken from ("A" or "B").
    taken_from_team: Mapped[str | None] = mapped_column(String(1))
    media_type: Mapped[str] = mapped_column(String(32))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    sha256: Mapped[str] = mapped_column(String(64))
    width: Mapped[int]
    height: Mapped[int]
    original_bytes: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Game(Base):
    """A game: two teams of two, a first dealer, and how the game ends.

    Its rounds are `Score` rows with this game_id; totals are computed from them on read.
    """

    __tablename__ = "games"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # [{"key": "A", "name": ..., "starting_score": 0, "players": [{"id": ..., "name": ...}, ...]}, {"key": "B", ...}]
    teams: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    first_dealer_id: Mapped[str] = mapped_column(String(36))
    # {"type": "rounds", "rounds": 4} or {"type": "target", "target": 10000}
    end_rule: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Score(Base):
    """A scored round: one board scan, the hand scans of the players' racks, and round inputs.

    Points aren't stored; they're computed from the scans' current readings and answers on
    every read, so answering a question or adding an adjustment updates the score.
    """

    __tablename__ = "scores"
    __table_args__ = (UniqueConstraint("game_id", "round_number", name="scores_game_round"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    board_scan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scans.id", ondelete="CASCADE"), index=True)
    # Set when this score is a round of a game.
    game_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"), index=True)
    round_number: Mapped[int | None]
    # Game rounds: who went out and who cut a perfect 30, by player id.
    round_meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # [{"scan_id": "...", "team": "A", "player_id": "..."}]
    hands: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default="[]")
    # RoundInputs JSON: super_samba_round, went_out, perfect_cuts, adjustments
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ScanFeedback(Base):
    """A player's note that a reading was wrong, with the readings before and after.

    The scan is re-read with the note; the rows are kept to improve the prompts.
    """

    __tablename__ = "scan_feedback"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    scan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scans.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    note: Mapped[str] = mapped_column(Text)
    reading_before: Mapped[dict[str, Any]] = mapped_column(JSONB)
    reading_after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # None if the re-read failed
    llm_job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("llm_jobs.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
