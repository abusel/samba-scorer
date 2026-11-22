"""Validate and normalize uploaded photos before sending them to the model."""

import base64
import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from app.errors import AppError

_FORMAT_TO_MEDIA_TYPE = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "GIF": "image/gif",
}
# The Messages API rejects images over 5 MB (base64-decoded) or 8000 px per side.
# We downscale well before that; card indices stay legible at this size.
_MAX_API_BYTES = 4_500_000
_MAX_LONG_EDGE = 2576
_EXIF_ORIENTATION = 0x0112


@dataclass(frozen=True)
class PreparedImage:
    media_type: str
    data: bytes
    sha256: str
    width: int
    height: int
    original_bytes: int

    @property
    def base64(self) -> str:
        return base64.standard_b64encode(self.data).decode("ascii")

    def meta(self) -> dict[str, object]:
        return {
            "sha256": self.sha256,
            "media_type": self.media_type,
            "width": self.width,
            "height": self.height,
            "original_bytes": self.original_bytes,
            "sent_bytes": len(self.data),
        }


def prepare_image(raw: bytes) -> PreparedImage:
    if not raw:
        raise AppError(400, "invalid_image", "The uploaded file is empty.")
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise AppError(400, "invalid_image", "The uploaded file is not a readable image.") from exc

    fmt = img.format or ""
    if fmt not in _FORMAT_TO_MEDIA_TYPE:
        raise AppError(
            400, "unsupported_image_type", f"Unsupported image format {fmt or 'unknown'}; use JPEG, PNG, WebP or GIF."
        )

    # Phone photos often store pixels sideways and rely on the EXIF orientation tag.
    needs_rotation = img.getexif().get(_EXIF_ORIENTATION, 1) != 1
    too_big = len(raw) > _MAX_API_BYTES or max(img.size) > _MAX_LONG_EDGE

    if needs_rotation or too_big:
        out = ImageOps.exif_transpose(img).convert("RGB")
        out.thumbnail((_MAX_LONG_EDGE, _MAX_LONG_EDGE), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        out.save(buf, format="JPEG", quality=90)
        data, media_type, size = buf.getvalue(), "image/jpeg", out.size
    else:
        data, media_type, size = raw, _FORMAT_TO_MEDIA_TYPE[fmt], img.size

    return PreparedImage(
        media_type=media_type,
        data=data,
        sha256=hashlib.sha256(raw).hexdigest(),
        width=size[0],
        height=size[1],
        original_bytes=len(raw),
    )
