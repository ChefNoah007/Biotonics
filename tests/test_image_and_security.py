import base64
import io

import pytest
from PIL import Image

from botanical_mcp.config import Secret
from botanical_mcp.core.exceptions import UnsafeURLError, ValidationError
from botanical_mcp.core.logging import redact
from botanical_mcp.services.image_processing import decode_base64_image, prepare_image
from botanical_mcp.services.url_safety import _is_public_ip, assert_public_url
from tests.conftest import make_jpeg

LIMITS = {"max_bytes": 5_000_000, "max_pixels": 50_000_000, "max_side": 1600}


def test_prepare_extracts_exif_and_strips_it():
    data = make_jpeg(exif_gps=(-33.9249, 18.4241))  # Cape Town
    img = prepare_image(data, source="test", organ="flower", **LIMITS)
    assert img.metadata.latitude == pytest.approx(-33.9249, abs=1e-3)
    assert img.metadata.longitude == pytest.approx(18.4241, abs=1e-3)
    assert img.metadata.taken_at.startswith("2026-05-14")
    reopened = Image.open(io.BytesIO(img.jpeg_bytes))
    assert not reopened.getexif()  # nothing sent to providers


def test_quality_flags_blurry_and_small():
    flat = make_jpeg(size=(300, 300), pattern=False)
    img = prepare_image(flat, source="t", **LIMITS)
    assert img.metadata.quality.score < 0.7
    assert any("blurry" in i for i in img.metadata.quality.issues)
    assert any("low resolution" in i for i in img.metadata.quality.issues)


def test_rejects_invalid_images():
    with pytest.raises(ValidationError):
        prepare_image(b"not an image", source="t", **LIMITS)
    with pytest.raises(ValidationError):
        prepare_image(make_jpeg(size=(100, 100)), source="t", **LIMITS)
    with pytest.raises(ValidationError):
        prepare_image(make_jpeg(), source="t", organ="root", **LIMITS)
    with pytest.raises(ValidationError):
        prepare_image(make_jpeg(), source="t", max_bytes=100, max_pixels=10**8, max_side=100)


def test_decompression_bomb_guard():
    with pytest.raises(ValidationError):
        prepare_image(
            make_jpeg(size=(2000, 2000), pattern=False), source="t", max_bytes=10**7, max_pixels=1_000_000, max_side=100
        )


def test_base64():
    raw = make_jpeg()
    assert decode_base64_image("data:image/jpeg;base64," + base64.b64encode(raw).decode(), 10**7) == raw
    with pytest.raises(ValidationError):
        decode_base64_image("@@@", 10**7)


@pytest.mark.parametrize(
    "ip", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "::1", "100.64.1.1", "::ffff:127.0.0.1", "0.0.0.0"]
)
def test_private_ips_blocked(ip):
    assert not _is_public_ip(ip)


def test_public_ip_allowed():
    assert _is_public_ip("8.8.8.8")


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/x.jpg",
        "http://localhost/x.jpg",
        "http://user:pw@example.com/x.jpg",
        "http://example.com:8080/x.jpg",
        "http://127.0.0.1/x.jpg",
        "http://metadata.google.internal/",
    ],
)
async def test_unsafe_urls(url):
    with pytest.raises((UnsafeURLError, ValidationError)):
        await assert_public_url(url)


def test_secret_never_printed():
    s = Secret("super-secret")
    assert "super-secret" not in repr(s) and "super-secret" not in str(s)
    assert s.get() == "super-secret"


def test_redact():
    assert "abc123" not in redact("https://my-api.plantnet.org/v2/identify/all?api-key=abc123&lang=de")
