"""Validate and normalize uploaded photos before sending them to the model."""

import base64
import hashlib
import io
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

from app.errors import AppError

# iPhones shoot HEIC by default. Pillow can read it with this plugin; the Messages API
# can't, so HEIC is always converted to JPEG below.
register_heif_opener()

# Formats the Messages API accepts as-is.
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
# Readable by us but not by the API; always re-encoded as JPEG.
_CONVERT_FORMATS = {"HEIF"}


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

    def content_block(self) -> dict[str, Any]:
        return {"type": "image", "source": {"type": "base64", "media_type": self.media_type, "data": self.base64}}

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
    if fmt not in _FORMAT_TO_MEDIA_TYPE and fmt not in _CONVERT_FORMATS:
        raise AppError(
            400,
            "unsupported_image_type",
            f"Unsupported image format {fmt or 'unknown'}; use HEIC, JPEG, PNG, WebP or GIF.",
        )

    # Phone photos often store pixels sideways and rely on the EXIF orientation tag.
    needs_rotation = img.getexif().get(_EXIF_ORIENTATION, 1) != 1
    too_big = len(raw) > _MAX_API_BYTES or max(img.size) > _MAX_LONG_EDGE

    if needs_rotation or too_big or fmt in _CONVERT_FORMATS:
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
