"""The Windows app keeps user data next to its executable, separate from the runtime."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def directory() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "FLTransfer"
    root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
    return root / "Data"


def persistent(name: str) -> Path:
    """Import the old settings/index once. Never move or delete the old user files."""
    target = directory() / name
    if sys.platform == "win32" and not target.exists() and name in {"settings.json", "favorites.json"}:
        previous = Path(os.environ.get("APPDATA", str(Path.home() / ".config"))) / "FLTransfer" / name
        if previous.is_file():
            payload = previous.read_bytes()
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with target.open("xb") as output:
                    output.write(payload)
            except FileExistsError:
                pass
    return target


def atomic_write(target: Path, data: bytes):
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, stage = tempfile.mkstemp(dir=target.parent, suffix=".part")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.replace(stage, target)
    finally:
        Path(stage).unlink(missing_ok=True)
