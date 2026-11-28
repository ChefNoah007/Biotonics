"""Image validation, quality assessment, EXIF extraction and privacy-preserving re-encoding.

Images sent to third-party identification services are always re-encoded as JPEG *without*
EXIF metadata (no GPS, no camera serials). Coordinates are only shared with a provider when
the caller passes them explicitly.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

from PIL import ExifTags, Image, ImageFilter, ImageOps, ImageStat, UnidentifiedImageError

from botanical_mcp.core.exceptions import ValidationError
from botanical_mcp.core.models import ImageMetadata, ImageQuality

try:  # optional HEIC/HEIF support for iPhone photos
    from pillow_heif import register_heif_opener  # type: ignore[import-not-found]

    register_heif_opener()
    HEIC_SUPPORTED = True
except ImportError:  # pragma: no cover - optional dependency
    HEIC_SUPPORTED = False

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tif", ".tiff"}
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "HEIF", "TIFF", "MPO"}
VALID_ORGANS = {"leaf", "flower", "fruit", "bark", "habit", "other", "auto"}
MIN_SIDE = 200


@dataclass
class PreparedImage:
    """An image ready to be sent to identification providers (EXIF stripped)."""

    jpeg_bytes: bytes
    metadata: ImageMetadata
    organ: str = "auto"
    original_bytes: bytes | None = None
    original_suffix: str = ".jpg"

    @property
    def b64(self) -> str:
        return base64.b64encode(self.jpeg_bytes).decode("ascii")


def _gps_to_decimal(values: tuple, ref: str | None) -> float | None:
    try:
        deg, minutes, seconds = (float(v) for v in values)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    dec = deg + minutes / 60 + seconds / 3600
    if ref in ("S", "W"):
        dec = -dec
    return round(dec, 6)


def extract_exif(img: Image.Image) -> dict[str, object]:
    out: dict[str, object] = {}
    try:
        exif = img.getexif()
    except Exception:
        return out
    if not exif:
        return out
    base = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
    try:
        sub = exif.get_ifd(ExifTags.IFD.Exif)
        base.update({ExifTags.TAGS.get(k, k): v for k, v in sub.items()})
    except Exception:  # noqa: S110
        pass
    taken = base.get("DateTimeOriginal") or base.get("DateTime")
    if isinstance(taken, str):
        out["taken_at"] = taken.replace(":", "-", 2).replace(" ", "T")
    make, model = base.get("Make"), base.get("Model")
    if model:
        out["camera"] = f"{make or ''} {model}".strip()
    try:
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    except Exception:
        gps = {}
    if gps:
        g = {ExifTags.GPSTAGS.get(k, k): v for k, v in gps.items()}
        if "GPSLatitude" in g and "GPSLongitude" in g:
            lat = _gps_to_decimal(g["GPSLatitude"], g.get("GPSLatitudeRef"))
            lon = _gps_to_decimal(g["GPSLongitude"], g.get("GPSLongitudeRef"))
            if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
                out["latitude"], out["longitude"] = lat, lon
    return out


def assess_quality(img: Image.Image) -> ImageQuality:
    width, height = img.size
    gray = ImageOps.grayscale(img)
    gray.thumbnail((512, 512))
    edges = gray.filter(ImageFilter.FIND_EDGES)
    w, h = edges.size
    edges = edges.crop((2, 2, max(3, w - 2), max(3, h - 2)))  # the filter produces artificial edges at the border
    sharpness = float(ImageStat.Stat(edges).var[0])
    brightness = float(ImageStat.Stat(gray).mean[0])
    issues: list[str] = []
    score = 1.0
    if min(width, height) < 400:
        issues.append("low resolution (shorter side < 400 px)")
        score -= 0.3
    if sharpness < 80:
        issues.append("image appears blurry or out of focus")
        score -= 0.35
    elif sharpness < 200:
        issues.append("image may be slightly soft")
        score -= 0.1
    if brightness < 40:
        issues.append("image is very dark")
        score -= 0.2
    elif brightness > 225:
        issues.append("image is overexposed")
        score -= 0.2
    return ImageQuality(
        width=width,
        height=height,
        megapixels=round(width * height / 1e6, 2),
        sharpness=round(sharpness, 1),
        brightness=round(brightness, 1),
        score=round(max(0.05, min(1.0, score)), 2),
        issues=issues,
    )


def prepare_image(
    data: bytes,
    *,
    source: str,
    organ: str = "auto",
    max_bytes: int,
    max_pixels: int,
    max_side: int,
    suffix: str = ".jpg",
) -> PreparedImage:
    if not data:
        raise ValidationError("image is empty")
    if len(data) > max_bytes:
        raise ValidationError(f"image exceeds maximum size of {max_bytes // (1024 * 1024)} MB")
    organ = (organ or "auto").lower()
    if organ not in VALID_ORGANS:
        raise ValidationError(f"organ must be one of {sorted(VALID_ORGANS)}")
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Image.DecompressionBombError as exc:
        raise ValidationError("image has too many pixels") from exc
    except (UnidentifiedImageError, OSError) as exc:
        hint = "" if HEIC_SUPPORTED else " (HEIC needs the optional 'pillow-heif' package)"
        raise ValidationError(f"file is not a supported image{hint}") from exc
    fmt = (img.format or "").upper()
    if fmt not in ALLOWED_FORMATS:
        raise ValidationError(f"unsupported image format {fmt or 'unknown'}")
    exif = extract_exif(img)
    img = ImageOps.exif_transpose(img)
    if min(img.size) < MIN_SIDE:
        raise ValidationError(f"image is too small ({img.size[0]}x{img.size[1]}); need at least {MIN_SIDE}px")
    rgb = img.convert("RGB")
    quality = assess_quality(rgb)
    rgb.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=90, optimize=True)  # no exif= → metadata stripped
    meta = ImageMetadata(
        sha256=hashlib.sha256(data).hexdigest(),
        format=fmt,
        bytes=len(data),
        quality=quality,
        taken_at=exif.get("taken_at"),  # type: ignore[arg-type]
        latitude=exif.get("latitude"),  # type: ignore[arg-type]
        longitude=exif.get("longitude"),  # type: ignore[arg-type]
        camera=exif.get("camera"),  # type: ignore[arg-type]
        organ=organ,
        source=source,
    )
    return PreparedImage(
        jpeg_bytes=buf.getvalue(),
        metadata=meta,
        organ=organ,
        original_bytes=data,
        original_suffix=suffix.lower() if suffix else ".jpg",
    )


def read_image_file(path: Path, max_bytes: int) -> bytes:
    path = path.expanduser()
    if not path.is_file():
        raise ValidationError(f"image file not found: {path}")
    if path.suffix.lower() not in IMAGE_EXTENSIONS:
        raise ValidationError(f"unsupported file extension '{path.suffix}' (allowed: {sorted(IMAGE_EXTENSIONS)})")
    if path.stat().st_size > max_bytes:
        raise ValidationError("image exceeds the configured maximum size")
    return path.read_bytes()


def decode_base64_image(value: str, max_bytes: int) -> bytes:
    if value.startswith("data:"):
        value = value.split(",", 1)[-1]
    if len(value) > max_bytes * 4 // 3 + 16:
        raise ValidationError("base64 image exceeds the configured maximum size")
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("invalid base64 image data") from exc


def strip_metadata(data: bytes, max_side: int | None = None) -> tuple[bytes, str]:
    """Re-encode an image without EXIF (used when archiving photos in the herbarium)."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    rgb = img.convert("RGB")
    if max_side:
        rgb.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=92, optimize=True)
    return buf.getvalue(), ".jpg"


def thumbnail_jpeg(data: bytes, max_side: int = 768) -> bytes:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=82)
    return buf.getvalue()
