"""Resolve immutable strategy catalogs and mutable runtime overlays."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


_CATALOG_FILES = {
    "BTCUSDT": "strategies.json",
    "ETHUSDT": "strategies_eth.json",
}


def _repo_root(repo_root: str | os.PathLike[str] | None = None) -> Path:
    if repo_root is not None:
        return Path(repo_root).resolve()
    return Path(__file__).resolve().parents[1]


def _catalog_filename(symbol: str) -> str:
    return _CATALOG_FILES.get(str(symbol).upper(), "strategies.json")


def source_catalog_path(symbol: str, repo_root: str | os.PathLike[str] | None = None) -> Path:
    return _repo_root(repo_root) / "backend" / "data" / _catalog_filename(symbol)


def runtime_catalog_path(symbol: str, repo_root: str | os.PathLike[str] | None = None) -> Path:
    return _repo_root(repo_root) / "backend" / "runtime" / "catalogs" / _catalog_filename(symbol)


def effective_catalog_path(symbol: str, repo_root: str | os.PathLike[str] | None = None) -> Path:
    """Return the runtime overlay when present, otherwise the static catalog."""
    runtime = runtime_catalog_path(symbol, repo_root)
    return runtime if runtime.exists() else source_catalog_path(symbol, repo_root)


def snapshot_meta_path(repo_root: str | os.PathLike[str] | None = None) -> Path:
    return _repo_root(repo_root) / "backend" / "data" / "engine_snapshot.json"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot_cursor(symbol: str, repo_root: str | os.PathLike[str] | None = None) -> dict[str, int] | None:
    """Candle close times (ms) up to which the shipped catalog is complete.

    Written by export_snapshot.py. None when there is no snapshot, or when the
    catalog was changed after it was taken: its open positions and end point can
    then not be trusted.
    """
    try:
        entry = json.loads(snapshot_meta_path(repo_root).read_text())["symbols"][str(symbol).upper()]
        if entry["catalog_sha256"] != file_sha256(source_catalog_path(symbol, repo_root)):
            return None
        return {str(tf): int(ms) for tf, ms in entry["cursor"].items()} or None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _is_open_trade(trade: dict) -> bool:
    status = str(trade.get("status", "")).upper()
    return status in {"OPEN", "RUNNING"} or trade.get("exit_time") == "RUNNING"


def _is_live_marker(marker: dict) -> bool:
    return (
        marker.get("isActive") is True
        or marker.get("isBreakeven") is True
        or str(marker.get("status", "")).upper() == "OPEN"
        or str(marker.get("text", "")).strip().upper().startswith("ACTIVE")
    )


def _runtime_lock_path(path: Path) -> Path:
    return path.with_name(f".{path.name}.lock")


def _write_json_unlocked(path: Path, payload: object, indent: int | None = None) -> None:
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w") as temp_file:
            # Without indent json uses its C encoder, about 10x faster on these files.
            temp_file.write(json.dumps(payload, indent=indent))
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def atomic_json_write(path: Path, payload: object) -> None:
    lock_path = _runtime_lock_path(path)
    with lock_path.open("a+") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            _write_json_unlocked(path, payload)
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


@contextmanager
def locked_json_catalog(path: str | os.PathLike[str]) -> Iterator[list[dict[str, Any]]]:
    """Hold the runtime lock across a read-modify-write catalog transaction."""
    catalog_path = Path(path)
    lock_path = _runtime_lock_path(catalog_path)
    with lock_path.open("a+") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            with catalog_path.open("r") as handle:
                catalog = json.load(handle)
            yield catalog
            _write_json_unlocked(catalog_path, catalog)
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def locked_json_catalog_read(path: str | os.PathLike[str]) -> list[dict[str, Any]]:
    """Read a runtime catalog without racing a writer."""
    catalog_path = Path(path)
    with _runtime_lock_path(catalog_path).open("a+") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_SH)
        try:
            return json.loads(catalog_path.read_text())
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def bootstrap_runtime_catalog(symbol: str, repo_root: str | os.PathLike[str] | None = None) -> Path:
    """Create the runtime overlay from the shipped catalog.

    Open positions are kept only for a verified snapshot: the engine then replays
    every later candle, so each position is still open or gets its real exit.
    Without one nobody knows what happened since, so they are dropped.
    """
    runtime = runtime_catalog_path(symbol, repo_root)
    if runtime.exists():
        return runtime
    verified = snapshot_cursor(symbol, repo_root) is not None
    runtime = ensure_runtime_catalog(symbol, repo_root)
    if verified:
        return runtime
    with runtime.open("r") as handle:
        catalog = json.load(handle)

    changed = False
    for strategy in catalog:
        original_trades = strategy.get("trades", [])
        original_markers = strategy.get("markers", [])
        clean_trades = [trade for trade in original_trades if not _is_open_trade(trade)]
        clean_markers = [marker for marker in original_markers if not _is_live_marker(marker)]
        if (
            clean_trades != original_trades
            or clean_markers != original_markers
            or strategy.get("has_active_signal") is not False
            or strategy.get("active_ticket") is not None
        ):
            changed = True
            strategy["trades"] = clean_trades
            strategy["markers"] = clean_markers
            strategy["has_active_signal"] = False
            strategy["active_ticket"] = None

    if changed:
        atomic_json_write(runtime, catalog)
    return runtime


def ensure_runtime_catalog(symbol: str, repo_root: str | os.PathLike[str] | None = None) -> Path:
    """Create a runtime overlay from the static catalog exactly once."""
    source = source_catalog_path(symbol, repo_root)
    runtime = runtime_catalog_path(symbol, repo_root)
    if runtime.exists():
        return runtime
    if not source.exists():
        raise FileNotFoundError(f"Static catalog not found: {source}")

    runtime.parent.mkdir(parents=True, exist_ok=True)
    lock_path = runtime.with_name(f".{runtime.name}.lock")
    with lock_path.open("a+") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        if runtime.exists():
            return runtime
        fd, temp_name = tempfile.mkstemp(prefix=f".{runtime.name}.", suffix=".tmp", dir=runtime.parent)
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as temp_file, source.open("rb") as source_file:
                shutil.copyfileobj(source_file, temp_file)
                temp_file.flush()
                os.fsync(temp_file.fileno())
            os.replace(temp_path, runtime)
        finally:
            if temp_path.exists():
                temp_path.unlink()
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
    return runtime
