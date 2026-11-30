"""File helpers for snapshots, recordings and motion events."""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

from fastapi import HTTPException

SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def safe_child(root: Path, name: str) -> Path:
    """Resolve *name* inside *root*, rejecting traversal and unknown files."""
    if not SAFE_NAME.fullmatch(name or ""):
        raise HTTPException(status_code=400, detail="非法的文件名")
    root_resolved = root.resolve()
    path = (root_resolved / name).resolve()
    if path.parent != root_resolved or not path.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return path


def save_bytes(root: Path, name: str, data: bytes) -> Path:
    if not SAFE_NAME.fullmatch(name):
        raise HTTPException(status_code=400, detail="非法的文件名")
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_bytes(data)
    return path


def delete_file(root: Path, name: str) -> None:
    path = safe_child(root, name)
    path.unlink(missing_ok=True)


def list_files(root: Path, suffixes: tuple[str, ...], limit: int = 100) -> list[dict]:
    if not root.exists():
        return []
    items: list[dict] = []
    for path in root.iterdir():
        if not path.is_file() or path.suffix.lower() not in suffixes:
            continue
        stat = path.stat()
        items.append(
            {
                "name": path.name,
                "size": stat.st_size,
                "sizeText": human_size(stat.st_size),
                "mtime": stat.st_mtime,
                "url": f"{root.name}/{path.name}",
            }
        )
    items.sort(key=lambda item: item["mtime"], reverse=True)
    return items[:limit]


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def disk_usage(path: Path) -> dict:
    target = path if path.exists() else path.parent
    try:
        usage = shutil.disk_usage(target)
        return {
            "total": usage.total,
            "free": usage.free,
            "used": usage.used,
            "totalText": human_size(usage.total),
            "freeText": human_size(usage.free),
        }
    except OSError:
        return {"total": 0, "free": 0, "used": 0, "totalText": "-", "freeText": "-"}


def timestamp_slug() -> str:
    return time.strftime("%Y%m%d-%H%M%S")
