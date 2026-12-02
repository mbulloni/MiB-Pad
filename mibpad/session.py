"""Sessione: schede aperte, buffer non salvati (hot exit), file recenti."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

CONFIG = Path(os.environ.get("MIBPAD_CONFIG", Path.home() / ".config" / "mib-pad"))
SESSION_FILE = CONFIG / "session.json"
BUFFERS = CONFIG / "buffers"


def load() -> dict:
    try:
        return json.loads(SESSION_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def save(data: dict) -> None:
    CONFIG.mkdir(parents=True, exist_ok=True)
    tmp = SESSION_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(SESSION_FILE)


def write_buffer(key: str, text: str) -> str:
    BUFFERS.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha1(key.encode()).hexdigest()[:16] + ".txt"
    (BUFFERS / name).write_text(text, "utf-8")
    return name


def read_buffer(name: str) -> str | None:
    try:
        return (BUFFERS / name).read_text("utf-8")
    except OSError:
        return None


def clear_buffers() -> None:
    if BUFFERS.is_dir():
        for f in BUFFERS.iterdir():
            try:
                f.unlink()
            except OSError:
                pass


def digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", errors="replace")).hexdigest()
