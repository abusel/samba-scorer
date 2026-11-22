import logging
from datetime import UTC, datetime
from typing import Annotated

import anthropic
from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.deps import CurrentUser, SessionDep
from app.errors import AppError, ErrorResponse
from app.llm.client import LlmCallError, get_anthropic_client
from app.llm.identify_hand import identify_hand
from app.llm.images import prepare_image
from app.models import CreditReason, LlmJob, LlmJobKind, LlmJobStatus
from app.schemas import IdentifyHandResponse
from app.services import credits

logger = logging.getLogger(__name__)
router = APIRouter(tags=["hands"])

# Outcomes where the model ran fine but there's no hand to return.
_OUTCOME_ERRORS = {
    "no_rack": ("no_rack_detected", "We couldn't find a card rack in this photo."),
    "unreadable": ("hand_unreadable", "We found a rack but couldn't read the cards."),
}
_LLM_ERROR_STATUS = {"image_rejected": 422, "llm_rate_limited": 503, "llm_misconfigured": 500}


@router.post(
    "/hands/identify",
    response_model=IdentifyHandResponse,
    responses={
        400: {"model": ErrorResponse, "description": "invalid_image / unsupported_image_type"},
        402: {"model": ErrorResponse, "description": "insufficient_credits"},
        413: {"model": ErrorResponse, "description": "image_too_large"},
        422: {"model": ErrorResponse, "description": "no_rack_detected / hand_unreadable / image_rejected"},
        502: {"model": ErrorResponse, "description": "llm_unavailable / llm_bad_output"},
    },
)
async def identify_hand_endpoint(
    user: CurrentUser,
    session: SessionDep,
    settings: Annotated[Settings, Depends(get_settings)],
    client: Annotated[anthropic.AsyncAnthropic, Depends(get_anthropic_client)],
    image: Annotated[UploadFile, File(description="Photo of one player's rack")],
) -> IdentifyHandResponse:
    raw = await image.read(settings.max_upload_bytes + 1)
    if len(raw) > settings.max_upload_bytes:
        raise AppError(413, "image_too_large", f"Images must be at most {settings.max_upload_bytes // 1_000_000} MB.")
    prepared = await run_in_threadpool(prepare_image, raw)

    # Record the job and take payment up front, in one transaction, so concurrent
    # requests can't spend the same credits. Refunded below if we can't deliver.
    cost = settings.identify_hand_credit_cost
    job = LlmJob(
        user_id=user.id,
        kind=LlmJobKind.IDENTIFY_HAND,
        status=LlmJobStatus.RUNNING,
        model=settings.llm_model,
        input_meta=prepared.meta(),
        credits_charged=cost,
        started_at=datetime.now(UTC),
    )
    session.add(job)
    await session.flush()
    if cost > 0:
        await credits.charge(session, user.id, cost, llm_job_id=job.id)
    await session.commit()

    async def fail(code: str, message: str, status: int) -> AppError:
        job.status = LlmJobStatus.FAILED
        job.error_code, job.error_message = code, message
        job.completed_at = datetime.now(UTC)
        if job.credits_charged > 0:
            await credits.grant(session, user.id, job.credits_charged, CreditReason.REFUND, llm_job_id=job.id)
            job.credits_charged = 0
        await session.commit()
        return AppError(status, code, message, {"job_id": str(job.id)})

    try:
        result = await identify_hand(
            client, prepared, model=settings.llm_model, effort=settings.llm_effort, max_tokens=settings.llm_max_tokens
        )
    except LlmCallError as exc:
        raise await fail(exc.code, exc.message, _LLM_ERROR_STATUS.get(exc.code, 502)) from exc
    except Exception as exc:
        # Anything unexpected (e.g. missing provider credentials) must still close out
        # the job and refund the user rather than leave credits stuck on a running job.
        logger.exception("identify_hand job %s crashed", job.id)
        raise await fail("internal_error", "Something went wrong reading the hand; you were not charged.", 500) from exc

    job.model = result.model
    job.input_tokens, job.output_tokens = result.input_tokens, result.output_tokens
    job.result = result.model_dump(mode="json", exclude={"model", "input_tokens", "output_tokens"})

    if result.outcome != "identified":
        code, message = _OUTCOME_ERRORS[result.outcome]
        raise await fail(code, result.notes or message, 422)

    job.status = LlmJobStatus.SUCCEEDED
    job.completed_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(user)

    return IdentifyHandResponse(
        job_id=job.id,
        cards=result.cards,
        card_count=len(result.cards),
        low_confidence_count=sum(c.confidence == "low" for c in result.cards),
        notes=result.notes,
        credits_charged=job.credits_charged,
        credit_balance=user.credit_balance,
    )
