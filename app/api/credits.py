from fastapi import APIRouter, Query
from sqlalchemy import select

from app.deps import AdminUser, CurrentUser, SessionDep
from app.errors import AppError
from app.models import CreditReason, CreditTransaction, User
from app.schemas import AdminGrantRequest, AdminGrantResponse, CreditsOut, CreditTransactionOut
from app.services import credits

router = APIRouter(tags=["credits"])


@router.get("/credits", response_model=CreditsOut)
async def get_credits(user: CurrentUser, session: SessionDep, limit: int = Query(50, ge=1, le=200)) -> CreditsOut:
    rows = await session.scalars(
        select(CreditTransaction)
        .where(CreditTransaction.user_id == user.id)
        .order_by(CreditTransaction.created_at.desc())
        .limit(limit)
    )
    return CreditsOut(
        balance=user.credit_balance,
        transactions=[CreditTransactionOut.model_validate(r) for r in rows],
    )


@router.post("/admin/credits/grant", response_model=AdminGrantResponse)
async def admin_grant(body: AdminGrantRequest, admin: AdminUser, session: SessionDep) -> AdminGrantResponse:
    target = await session.scalar(select(User).where(User.email == body.email.lower()))
    if target is None:
        raise AppError(404, "user_not_found", "No user with that email.")
    note = body.note or f"granted by {admin.email}"
    balance = await credits.grant(session, target.id, body.amount, CreditReason.ADMIN_GRANT, note=note)
    await session.commit()
    return AdminGrantResponse(user_id=target.id, balance=balance)
