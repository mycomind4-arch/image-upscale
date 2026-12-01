"""Bounded and format-aware validation for untrusted image uploads."""

from __future__ import annotations

import io
import warnings

from fastapi import HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_DECODE_PIXELS = 50_000_000
ALLOWED_MIMES = {"image/jpeg", "image/png", "image/webp", "image/tiff"}
ALLOWED_FORMATS = {"jpeg", "png", "webp", "tiff"}
_FORMAT_MIMES = {
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "tiff": "image/tiff",
}
_READ_CHUNK_BYTES = 1024 * 1024


async def read_limited_upload(upload: UploadFile) -> bytes:
    """Read an upload incrementally and stop at the configured byte limit."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(min(_READ_CHUNK_BYTES, MAX_UPLOAD_BYTES + 1 - total))
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_UPLOAD_BYTES:
            await upload.close()
            raise HTTPException(
                413,
                f"File too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def validate_and_decode(data: bytes, declared_mime: str | None = None) -> Image.Image:
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"File too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)")
    if declared_mime and declared_mime not in ALLOWED_MIMES:
        raise HTTPException(
            415,
            f"Unsupported file type: {declared_mime}. Allowed: {', '.join(sorted(ALLOWED_MIMES))}",
        )

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
            detected_format = (image.format or "").lower()
            if detected_format not in ALLOWED_FORMATS:
                raise HTTPException(415, f'Detected format "{image.format}" is not supported')
            expected_mime = _FORMAT_MIMES[detected_format]
            if declared_mime and declared_mime != expected_mime:
                raise HTTPException(415, "Declared MIME type does not match the detected image format")

            pixels = image.width * image.height
            if pixels > MAX_DECODE_PIXELS:
                raise HTTPException(
                    413,
                    f"Image too large: {pixels:,} pixels (max {MAX_DECODE_PIXELS:,})",
                )
            # Dimensions and format are checked before the decoder allocates pixel buffers.
            image.load()
    except HTTPException:
        raise
    except UnidentifiedImageError as exc:
        raise HTTPException(400, "File is not a recognized image") from exc
    except (Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
        raise HTTPException(413, "Image dimensions exceed the safe decode limit") from exc
    except Exception as exc:
        raise HTTPException(400, f"Failed to decode image: {str(exc)}") from exc

    return image.convert("RGB")
