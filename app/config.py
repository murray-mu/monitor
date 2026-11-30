"""Runtime configuration, loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "视野 · WebCam Monitor"
VERSION = "1.0.0"


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


@dataclass(slots=True)
class Settings:
    """All tunables for the monitor server."""

    host: str = "0.0.0.0"
    port: int = 8000
    fake_camera: bool = False
    data_dir: Path = field(default_factory=lambda: Path("data"))
    max_fps: int = 15
    jpeg_quality: int = 80
    token: str = ""
    scan_limit: int = 6
    motion_min_area: int = 1200
    motion_cooldown: float = 5.0
    capture_width: int = 1280
    capture_height: int = 720

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            host=os.getenv("MONITOR_HOST", "0.0.0.0"),
            port=_env_int("MONITOR_PORT", 8000),
            fake_camera=_env_bool("MONITOR_FAKE_CAMERA"),
            data_dir=Path(os.getenv("MONITOR_DATA_DIR", "data")),
            max_fps=max(1, _env_int("MONITOR_MAX_FPS", 15)),
            jpeg_quality=min(95, max(30, _env_int("MONITOR_JPEG_QUALITY", 80))),
            token=os.getenv("MONITOR_TOKEN", "").strip(),
            scan_limit=max(1, _env_int("MONITOR_SCAN_LIMIT", 6)),
            motion_min_area=max(100, _env_int("MONITOR_MOTION_MIN_AREA", 1200)),
            motion_cooldown=max(1.0, _env_float("MONITOR_MOTION_COOLDOWN", 5.0)),
            capture_width=max(320, _env_int("MONITOR_WIDTH", 1280)),
            capture_height=max(240, _env_int("MONITOR_HEIGHT", 720)),
        )

    @property
    def snapshots_dir(self) -> Path:
        return self.data_dir / "snapshots"

    @property
    def recordings_dir(self) -> Path:
        return self.data_dir / "recordings"

    @property
    def events_dir(self) -> Path:
        return self.data_dir / "events"

    def ensure_dirs(self) -> None:
        for path in (self.snapshots_dir, self.recordings_dir, self.events_dir):
            path.mkdir(parents=True, exist_ok=True)
