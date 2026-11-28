"""Multi-photo scan flow shared by hand and board scans.

create_scan  first photo: create the scan, charge once, read it
add_photo    another photo: re-read all photos together (free); an unusable photo is
             discarded and the scan keeps its previous reading

The model can ask for another photo; while it does and the photo cap isn't reached the
status is "needs_more_photos", at the cap it's "incomplete" (questions fill the gaps).
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError
from app.llm.client import StructuredResult
from app.llm.feedback import Correction
from app.llm.images import PreparedImage
from app.models import LlmJobKind, Scan, ScanFeedback, ScanKind, ScanPhoto, ScanStatus
from app.services import jobs

PhotoInput = tuple[PreparedImage, str | None]  # image, team whose seat it was taken from (boards)


@dataclass(frozen=True)
class ScanSpec:
    kind: ScanKind
    job_kind: LlmJobKind
    model: str
    cost: int
    max_photos: int
    # reading.outcome -> (error code, fallback message) for readings with nothing usable
    outcome_errors: dict[str, tuple[str, str]]
    # read(photos, correction): correction is the player's note when re-reading with feedback
    read: Callable[[list[PhotoInput], Correction | None], Awaitable[StructuredResult[Any]]]
    # The stored reading as compact text, shown to the model alongside a player's note
    summarize: Callable[[dict[str, Any]], str]
    max_feedback: int = 5


async def create_scan(
    session: AsyncSession,
    user_id: uuid.UUID,
    spec: ScanSpec,
    image: PreparedImage,
    *,
    taken_from_team: str | None = None,
    team_names: dict[str, str] | None = None,
    context: dict[str, Any] | None = None,
) -> Scan:
    scan = Scan(
        user_id=user_id,
        kind=spec.kind,
        status=ScanStatus.NEEDS_MORE_PHOTOS,
        team_names=team_names,
        context=context or {},
    )
    session.add(scan)
    await session.flush()
    session.add(_photo_row(scan.id, 0, image, taken_from_team))
    # Charged once, on the first photo; later photos are free up to the cap.
    job = await jobs.start_job(
        session,
        user_id=user_id,
        kind=spec.job_kind,
        model=spec.model,
        input_meta={"photos": [_meta(image, taken_from_team)]},
        cost=spec.cost,
        scan_id=scan.id,
    )
    await session.commit()

    async def mark_failed() -> None:
        scan.status = ScanStatus.FAILED

    await _read(session, spec, scan, job, [(image, taken_from_team)], cleanup=mark_failed)
    return scan


async def add_photo(
    session: AsyncSession, spec: ScanSpec, scan: Scan, image: PreparedImage, *, taken_from_team: str | None = None
) -> int:
    """Add a photo and re-read; returns the new photo count."""
    if scan.status == ScanStatus.FAILED:
        raise _failed()
    existing = await load_photos(session, scan.id)
    if len(existing) >= spec.max_photos:
        raise AppError(409, "photo_limit_reached", f"A scan can have at most {spec.max_photos} photos.")

    photos = [(_to_prepared(p), p.taken_from_team) for p in existing] + [(image, taken_from_team)]
    new_photo = _photo_row(scan.id, len(existing), image, taken_from_team)
    session.add(new_photo)
    job = await jobs.start_job(
        session,
        user_id=scan.user_id,
        kind=spec.job_kind,
        model=spec.model,
        input_meta={"photos": [_meta(img, team) for img, team in photos]},
        cost=0,
        scan_id=scan.id,
    )
    try:
        await session.commit()
    except IntegrityError as exc:  # another photo for this scan landed at the same position
        await session.rollback()
        raise AppError(409, "photo_upload_conflict", "Another photo is being added to this scan; try again.") from exc

    async def drop_photo() -> None:
        await session.delete(new_photo)

    await _read(session, spec, scan, job, photos, cleanup=drop_photo)
    return len(photos)


async def refine_scan(session: AsyncSession, spec: ScanSpec, scan: Scan, note: str) -> int:
    """Read a scan's photos again with the player's note about what the reading got wrong.

    Keeps the note and both readings (for improving the prompts). On success the new
    reading replaces the old one; answers are reset since cards and piles may renumber.
    Returns the photo count.
    """
    if scan.status == ScanStatus.FAILED:
        raise _failed()
    used = await session.scalar(select(func.count()).select_from(ScanFeedback).where(ScanFeedback.scan_id == scan.id))
    if (used or 0) >= spec.max_feedback:
        raise AppError(
            409, "feedback_limit", f"This scan has been re-read {spec.max_feedback} times; fix the rest by hand."
        )

    existing = await load_photos(session, scan.id)
    photos = [(_to_prepared(p), p.taken_from_team) for p in existing]
    before = dict(scan.result or {})
    job = await jobs.start_job(
        session,
        user_id=scan.user_id,
        kind=spec.job_kind,
        model=spec.model,
        input_meta={"photos": [_meta(img, team) for img, team in photos], "feedback": note},
        cost=0,
        scan_id=scan.id,
    )
    feedback = ScanFeedback(scan_id=scan.id, user_id=scan.user_id, note=note, reading_before=before, llm_job_id=job.id)
    session.add(feedback)
    await session.commit()

    async def keep_reading() -> None:
        """A failed re-read leaves the scan as it was."""

    await _read(
        session,
        spec,
        scan,
        job,
        photos,
        cleanup=keep_reading,
        correction=Correction(previous=spec.summarize(before), note=note),
    )
    feedback.reading_after = scan.result
    await session.commit()
    return len(photos)


async def _read(
    session: AsyncSession,
    spec: ScanSpec,
    scan: Scan,
    job: Any,
    photos: list[PhotoInput],
    *,
    cleanup: Callable[[], Awaitable[None]],
    correction: Correction | None = None,
) -> None:
    result = await jobs.run_job(session, job, spec.read(photos, correction), cleanup=cleanup)
    reading = result.parsed
    jobs.record_result(job, reading)
    if reading.outcome != "identified":
        code, message = spec.outcome_errors[reading.outcome]
        raise await jobs.fail_job(session, job, code, reading.notes or message, 422, cleanup=cleanup)

    scan.result = reading.model_dump(mode="json")
    scan.answers = {}  # a new reading can renumber cards, melds and piles
    if reading.complete:
        scan.status = ScanStatus.COMPLETE
    elif len(photos) < spec.max_photos:
        scan.status = ScanStatus.NEEDS_MORE_PHOTOS
    else:
        scan.status = ScanStatus.INCOMPLETE
    jobs.succeed_job(job)
    await session.commit()


async def load_scan(session: AsyncSession, user_id: uuid.UUID, scan_id: uuid.UUID, kind: ScanKind) -> Scan:
    scan = await session.get(Scan, scan_id)
    if scan is None or scan.user_id != user_id or scan.kind != kind:
        raise AppError(404, "scan_not_found", f"No {kind} scan with that id.")
    return scan


def require_reading(scan: Scan) -> dict[str, Any]:
    if scan.status == ScanStatus.FAILED or scan.result is None:
        raise _failed()
    return scan.result


async def load_photos(session: AsyncSession, scan_id: uuid.UUID) -> list[ScanPhoto]:
    rows = await session.scalars(select(ScanPhoto).where(ScanPhoto.scan_id == scan_id).order_by(ScanPhoto.position))
    return list(rows)


async def count_photos(session: AsyncSession, scan_id: uuid.UUID) -> int:
    return await session.scalar(select(func.count()).select_from(ScanPhoto).where(ScanPhoto.scan_id == scan_id)) or 0


def _failed() -> AppError:
    return AppError(409, "scan_failed", "This scan's first photo couldn't be read; start a new scan.")


def _meta(image: PreparedImage, taken_from_team: str | None) -> dict[str, Any]:
    meta = image.meta()
    if taken_from_team:
        meta["taken_from_team"] = taken_from_team
    return meta


def _photo_row(scan_id: uuid.UUID, position: int, img: PreparedImage, taken_from_team: str | None) -> ScanPhoto:
    return ScanPhoto(
        scan_id=scan_id,
        position=position,
        taken_from_team=taken_from_team,
        media_type=img.media_type,
        data=img.data,
        sha256=img.sha256,
        width=img.width,
        height=img.height,
        original_bytes=img.original_bytes,
    )


def _to_prepared(p: ScanPhoto) -> PreparedImage:
    return PreparedImage(
        media_type=p.media_type,
        data=p.data,
        sha256=p.sha256,
        width=p.width,
        height=p.height,
        original_bytes=p.original_bytes,
    )
