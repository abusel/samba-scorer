from typing import Annotated

import anthropic
from fastapi import APIRouter, Depends, File, UploadFile

from app.api.uploads import read_image_upload
from app.config import Settings, get_settings
from app.deps import CurrentUser, SessionDep
from app.errors import ErrorResponse
from app.llm.client import LlmOptions, get_anthropic_client
from app.llm.identify_hand import identify_hand
from app.models import LlmJobKind
from app.schemas import IdentifyHandResponse
from app.services import jobs

router = APIRouter(tags=["hands"])

# Outcomes where the model ran fine but there's no hand to return.
_OUTCOME_ERRORS = {
    "no_rack": ("no_rack_detected", "We couldn't find a card rack in this photo."),
    "unreadable": ("hand_unreadable", "We found a rack but couldn't read the cards."),
}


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
    prepared = await read_image_upload(image, settings)

    # Record the job and take payment up front, in one transaction, so concurrent
    # requests can't spend the same credits. Refunded if we can't deliver.
    job = await jobs.start_job(
        session,
        user_id=user.id,
        kind=LlmJobKind.IDENTIFY_HAND,
        model=settings.llm_model,
        input_meta=prepared.meta(),
        cost=settings.identify_hand_credit_cost,
    )
    await session.commit()

    result = await jobs.run_job(session, job, identify_hand(client, prepared, LlmOptions.from_settings(settings)))
    reading = result.parsed
    jobs.record_result(job, reading)

    if reading.outcome != "identified":
        code, message = _OUTCOME_ERRORS[reading.outcome]
        raise await jobs.fail_job(session, job, code, reading.notes or message, 422)

    jobs.succeed_job(job)
    await session.commit()
    await session.refresh(user)

    return IdentifyHandResponse(
        job_id=job.id,
        cards=reading.cards,
        card_count=len(reading.cards),
        low_confidence_count=sum(c.confidence == "low" for c in reading.cards),
        notes=reading.notes,
        credits_charged=job.credits_charged,
        credit_balance=user.credit_balance,
    )
