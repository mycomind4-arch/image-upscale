import asyncio
import io

import pytest
from fastapi import HTTPException
from PIL import Image

from backend import upload_validation
from backend.upload_validation import read_limited_upload, validate_and_decode


class FakeUpload:
    def __init__(self, data: bytes):
        self.data = data
        self.bytes_read = 0
        self.closed = False

    async def read(self, size: int = -1) -> bytes:
        chunk = self.data[:size]
        self.data = self.data[len(chunk):]
        self.bytes_read += len(chunk)
        return chunk

    async def close(self) -> None:
        self.closed = True


def png_bytes(width: int = 8, height: int = 8) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(output, format="PNG")
    return output.getvalue()


def test_valid_png_is_decoded() -> None:
    image = validate_and_decode(png_bytes(), "image/png")
    assert image.size == (8, 8)
    assert image.mode == "RGB"


def test_declared_mime_must_match_detected_format() -> None:
    with pytest.raises(HTTPException) as error:
        validate_and_decode(png_bytes(), "image/jpeg")
    assert error.value.status_code == 415


def test_rejects_oversized_dimensions_before_pixel_decode(monkeypatch) -> None:
    class HeaderOnlyImage:
        format = "PNG"
        width = 10_000
        height = 10_000
        loaded = False

        def load(self) -> None:
            self.loaded = True
            raise AssertionError("pixel decoder must not run for oversized dimensions")

        def convert(self, mode: str):
            raise AssertionError("oversized image must be rejected before conversion")

    fake = HeaderOnlyImage()
    monkeypatch.setattr(upload_validation.Image, "open", lambda _: fake)
    with pytest.raises(HTTPException) as error:
        validate_and_decode(b"header-only", "image/png")
    assert error.value.status_code == 413
    assert fake.loaded is False


def test_read_limited_upload_stops_at_first_byte_over_limit(monkeypatch) -> None:
    monkeypatch.setattr(upload_validation, "MAX_UPLOAD_BYTES", 3)
    upload = FakeUpload(b"abcd-and-more")
    with pytest.raises(HTTPException) as error:
        asyncio.run(read_limited_upload(upload))
    assert error.value.status_code == 413
    assert upload.bytes_read == 4
    assert upload.closed is True
    assert upload.data == b"-and-more"


def test_read_limited_upload_returns_small_file() -> None:
    upload = FakeUpload(b"small image")
    assert asyncio.run(read_limited_upload(upload)) == b"small image"
    assert upload.closed is False


def test_direct_decode_still_enforces_byte_limit(monkeypatch) -> None:
    monkeypatch.setattr(upload_validation, "MAX_UPLOAD_BYTES", 3)
    with pytest.raises(HTTPException) as error:
        validate_and_decode(b"four", "image/png")
    assert error.value.status_code == 413
