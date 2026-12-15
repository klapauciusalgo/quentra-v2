"""Altseason Early-Warning dashboard (public, read-only).

GET /api/altseason   rule state (OFF | WATCH | CONFIRM | HOLD), condition values, daily series,
                     alerts, episodes and research tables.

The JSON is produced offline by the research exporter
(cursor-btc scripts/altseason/14_export_dashboard.py). The committed seed lives in
backend/data/altseason.json; a daily refresh (altseason_refresh.py) writes
backend/runtime/altseason.json, which is served instead when it is newer.
The parsed document is cached in memory and reloaded when the file's mtime changes.
"""
from __future__ import annotations

import json
import os
import threading
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SEED_PATH = os.path.join(BASE_DIR, "data", "altseason.json")
RUNTIME_PATH = os.path.join(BASE_DIR, "runtime", "altseason.json")

router = APIRouter()

_lock = threading.Lock()
_cache: dict = {"key": None, "body": None, "doc": None}


def _mtime(path: str) -> Optional[float]:
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def source_path(seed: str = None, runtime: str = None) -> Optional[str]:
    """The runtime override when present and newer than the seed, else the seed."""
    seed = seed or SEED_PATH
    runtime = runtime or RUNTIME_PATH
    ms, mr = _mtime(seed), _mtime(runtime)
    if mr is not None and (ms is None or mr >= ms):
        return runtime
    return seed if ms is not None else None


def _load(path: str) -> tuple[bytes, dict]:
    with open(path, "rb") as fh:
        raw = fh.read()
    doc = json.loads(raw)
    if not isinstance(doc, dict) or "state" not in doc or "series" not in doc:
        raise ValueError(f"{path}: not an altseason document")
    return raw, doc


def load_document() -> tuple[bytes, dict]:
    """Raw JSON bytes + parsed doc, cached by (path, mtime). A broken runtime file falls back to the seed."""
    path = source_path()
    if path is None:
        raise FileNotFoundError("altseason.json not found")
    key = (path, _mtime(path))
    with _lock:
        if _cache["key"] == key:
            return _cache["body"], _cache["doc"]
        try:
            raw, doc = _load(path)
        except (OSError, ValueError):
            if path == SEED_PATH:
                raise
            key = (SEED_PATH, _mtime(SEED_PATH))
            raw, doc = _load(SEED_PATH)
        _cache.update(key=key, body=raw, doc=doc)
        return raw, doc


@router.get("/api/altseason")
async def get_altseason():
    try:
        raw, _ = load_document()
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="Altseason data unavailable")
    # Updated once a day; let browsers/proxies reuse it briefly.
    return Response(content=raw, media_type="application/json",
                    headers={"Cache-Control": "public, max-age=300"})
