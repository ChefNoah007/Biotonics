"""Coordinate validation and helpers."""

from __future__ import annotations

import math

from botanical_mcp.core.exceptions import ValidationError


def validate_coordinates(lat: float | None, lon: float | None) -> tuple[float, float] | None:
    if lat is None and lon is None:
        return None
    if lat is None or lon is None:
        raise ValidationError("latitude and longitude must be given together")
    if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        raise ValidationError("latitude must be in [-90, 90] and longitude in [-180, 180]")
    return float(lat), float(lon)


def round_coordinates(lat: float, lon: float, precision: int) -> tuple[float, float]:
    return round(lat, precision), round(lon, precision)


def hemisphere(lat: float) -> str:
    return "northern" if lat >= 0 else "southern"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def validate_country(code: str | None) -> str | None:
    if code is None:
        return None
    code = code.strip().upper()
    if len(code) != 2 or not code.isalpha():
        raise ValidationError("country must be an ISO 3166-1 alpha-2 code such as 'DE', 'BR' or 'ZA'")
    return code
