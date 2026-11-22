"""LLM job lifecycle shared by every endpoint that calls the model.

start_job  -> records the job and takes payment in the caller's transaction
run_job    -> awaits the LLM call; on any failure closes the job, refunds, commits, raises AppError
fail_job   -> same close-out for "the model answered, but there's nothing usable" outcomes
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError
from app.llm.client import LlmCallError, StructuredResult
from app.models import CreditReason, LlmJob, LlmJobKind, LlmJobStatus
from app.services import credits

logger = logging.getLogger(__name__)

_LLM_ERROR_STATUS = {"image_rejected": 422, "llm_rate_limited": 503, "llm_misconfigured": 500}


async def start_job(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    kind: LlmJobKind,
    model: str,
    input_meta: dict[str, Any],
    cost: int,
    board_scan_id: uuid.UUID | None = None,
) -> LlmJob:
    """Add a running job and charge `cost`. The caller commits; nothing is charged if it doesn't."""
    job = LlmJob(
        user_id=user_id,
        kind=kind,
        status=LlmJobStatus.RUNNING,
        model=model,
        input_meta=input_meta,
        credits_charged=cost,
        board_scan_id=board_scan_id,
        started_at=datetime.now(UTC),
    )
    session.add(job)
    await session.flush()
    if cost > 0:
        await credits.charge(session, user_id, cost, llm_job_id=job.id)
    return job


async def fail_job(
    session: AsyncSession,
    job: LlmJob,
    code: str,
    message: str,
    status: int,
    *,
    cleanup: Callable[[], Awaitable[None]] | None = None,
) -> AppError:
    """Mark failed, refund, run cleanup, commit. Returns the AppError for the caller to raise."""
    job.status = LlmJobStatus.FAILED
    job.error_code, job.error_message = code, message
    job.completed_at = datetime.now(UTC)
    if job.credits_charged > 0:
        await credits.grant(session, job.user_id, job.credits_charged, CreditReason.REFUND, llm_job_id=job.id)
        job.credits_charged = 0
    if cleanup:
        await cleanup()
    await session.commit()
    return AppError(status, code, message, {"job_id": str(job.id)})


async def run_job[T: BaseModel](
    session: AsyncSession,
    job: LlmJob,
    call: Awaitable[StructuredResult[T]],
    *,
    cleanup: Callable[[], Awaitable[None]] | None = None,
) -> StructuredResult[T]:
    try:
        result = await call
    except LlmCallError as exc:
        raise await fail_job(
            session, job, exc.code, exc.message, _LLM_ERROR_STATUS.get(exc.code, 502), cleanup=cleanup
        ) from exc
    except Exception as exc:
        # Anything unexpected (e.g. missing provider credentials) must still close out
        # the job and refund the user rather than leave credits stuck on a running job.
        logger.exception("%s job %s crashed", job.kind, job.id)
        raise await fail_job(
            session, job, "internal_error", "Something went wrong; you were not charged.", 500, cleanup=cleanup
        ) from exc

    job.model = result.model
    job.input_tokens, job.output_tokens = result.input_tokens, result.output_tokens
    return result


def record_result(job: LlmJob, parsed: Any) -> None:
    job.result = parsed.model_dump(mode="json")


def succeed_job(job: LlmJob) -> None:
    job.status = LlmJobStatus.SUCCEEDED
    job.completed_at = datetime.now(UTC)
