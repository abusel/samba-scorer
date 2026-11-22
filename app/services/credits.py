"""Credit ledger. Every balance change is a single atomic UPDATE plus a ledger row,
so concurrent requests can't overspend. Callers own the transaction (commit)."""

import uuid

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError
from app.models import CreditReason, CreditTransaction, User


class InsufficientCreditsError(AppError):
    def __init__(self, required: int):
        super().__init__(402, "insufficient_credits", "Not enough credits for this action.", {"required": required})


async def _apply(
    session: AsyncSession,
    user_id: uuid.UUID,
    delta: int,
    reason: CreditReason,
    llm_job_id: uuid.UUID | None,
    note: str | None,
) -> int:
    stmt = update(User).where(User.id == user_id)
    if delta < 0:
        stmt = stmt.where(User.credit_balance >= -delta)
    result = await session.execute(
        stmt.values(credit_balance=User.credit_balance + delta).returning(User.credit_balance)
    )
    new_balance = result.scalar_one_or_none()
    if new_balance is None:
        raise InsufficientCreditsError(required=-delta)
    session.add(
        CreditTransaction(
            user_id=user_id, amount=delta, balance_after=new_balance, reason=reason, llm_job_id=llm_job_id, note=note
        )
    )
    return new_balance


async def charge(
    session: AsyncSession,
    user_id: uuid.UUID,
    amount: int,
    *,
    llm_job_id: uuid.UUID | None = None,
    note: str | None = None,
) -> int:
    if amount <= 0:
        raise ValueError("charge amount must be positive")
    return await _apply(session, user_id, -amount, CreditReason.CHARGE, llm_job_id, note)


async def grant(
    session: AsyncSession,
    user_id: uuid.UUID,
    amount: int,
    reason: CreditReason,
    *,
    llm_job_id: uuid.UUID | None = None,
    note: str | None = None,
) -> int:
    if amount <= 0:
        raise ValueError("grant amount must be positive")
    return await _apply(session, user_id, amount, reason, llm_job_id, note)
