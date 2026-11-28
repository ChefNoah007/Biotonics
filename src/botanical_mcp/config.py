"""Runtime configuration.

All secrets come from environment variables (optionally loaded from a ``.env`` file).
Nothing in this module ever logs or returns secret values.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from botanical_mcp import __version__

_PACKAGE_DATA = Path(__file__).parent / "data"


def _load_dotenv(path: Path) -> None:
    """Minimal, safe .env loader (KEY=VALUE lines, no shell expansion, never overrides real env)."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def _env_bool(name: str, default: bool) -> bool:
    value = _env(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    value = _env(name)
    try:
        return float(value) if value is not None else default
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    return int(_env_float(name, float(default)))


@dataclass(frozen=True)
class Secret:
    """Wraps an API key so it never shows up in repr(), logs or tool output."""

    _value: str | None = field(repr=False, default=None)

    def get(self) -> str | None:
        return self._value

    def __bool__(self) -> bool:
        return bool(self._value)

    def __repr__(self) -> str:
        return "Secret(set)" if self._value else "Secret(unset)"

    __str__ = __repr__


@dataclass
class Settings:
    plant_id_api_key: Secret = field(default_factory=Secret)
    plantnet_api_key: Secret = field(default_factory=Secret)
    bhl_api_key: Secret = field(default_factory=Secret)
    plantnet_project: str = "all"
    language: str = "de"
    contact_email: str | None = None

    project_root: Path = field(default_factory=Path.cwd)
    herbarium_dir: Path = field(default_factory=lambda: Path.cwd() / "herbarium")
    reports_dir: Path = field(default_factory=lambda: Path.cwd() / "reports")
    cache_path: Path | None = None
    cache_enabled: bool = True

    http_timeout: float = 20.0
    identification_timeout: float = 45.0
    max_retries: int = 3
    max_image_bytes: int = 15 * 1024 * 1024
    max_image_pixels: int = 60_000_000
    provider_image_max_side: int = 1600
    allow_remote_images: bool = True
    location_precision: int = 3
    strip_exif_in_herbarium: bool = True
    ranking: dict[str, Any] = field(default_factory=dict)

    @property
    def user_agent(self) -> str:
        contact = f"; {self.contact_email}" if self.contact_email else ""
        return f"WorldBotanicalIntelligenceMCP/{__version__} (+https://github.com/world-botanical-intelligence-mcp{contact})"

    @classmethod
    def from_env(cls, project_root: Path | None = None) -> Settings:
        root = Path(_env("BOTANICAL_PROJECT_ROOT") or project_root or Path.cwd()).expanduser().resolve()
        _load_dotenv(root / ".env")
        herbarium = Path(_env("BOTANICAL_HERBARIUM_DIR") or root / "herbarium").expanduser().resolve()
        reports = Path(_env("BOTANICAL_REPORTS_DIR") or root / "reports").expanduser().resolve()
        cache_path_env = _env("BOTANICAL_CACHE_PATH")
        cache_path = Path(cache_path_env).expanduser() if cache_path_env else root / ".cache" / "botanical.sqlite3"
        ranking_path = _env("BOTANICAL_RANKING_CONFIG")
        return cls(
            plant_id_api_key=Secret(_env("PLANT_ID_API_KEY")),
            plantnet_api_key=Secret(_env("PLANTNET_API_KEY")),
            bhl_api_key=Secret(_env("BHL_API_KEY")),
            plantnet_project=_env("PLANTNET_PROJECT", "all") or "all",
            language=_env("BOTANICAL_LANGUAGE", "de") or "de",
            contact_email=_env("BOTANICAL_CONTACT_EMAIL"),
            project_root=root,
            herbarium_dir=herbarium,
            reports_dir=reports,
            cache_path=cache_path,
            cache_enabled=_env_bool("BOTANICAL_CACHE_ENABLED", True),
            http_timeout=_env_float("BOTANICAL_HTTP_TIMEOUT", 20.0),
            identification_timeout=_env_float("BOTANICAL_IDENTIFICATION_TIMEOUT", 45.0),
            max_retries=_env_int("BOTANICAL_MAX_RETRIES", 3),
            max_image_bytes=_env_int("BOTANICAL_MAX_IMAGE_MB", 15) * 1024 * 1024,
            allow_remote_images=_env_bool("BOTANICAL_ALLOW_REMOTE_IMAGES", True),
            location_precision=_env_int("BOTANICAL_LOCATION_PRECISION", 3),
            strip_exif_in_herbarium=_env_bool("BOTANICAL_STRIP_EXIF", True),
            ranking=load_ranking_config(Path(ranking_path) if ranking_path else None),
        )


def load_ranking_config(path: Path | None = None) -> dict[str, Any]:
    """Load ranking weights. Uses ``yaml.safe_load`` only (no arbitrary object construction)."""
    default = yaml.safe_load((_PACKAGE_DATA / "ranking.yaml").read_text(encoding="utf-8"))
    if path is None:
        return default
    override = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return _deep_merge(default, override)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged
