"""Personal data the app keeps on this computer, and deleting it.

What can hold personal data (names, emails, birth dates...) after you use the app:
  * Recent lookups (recent.json in the app folder, encrypted)
  * Saved Bulk Runner results (the results folder, encrypted)
  * Request bodies you typed personal data into (request-bodies.json in the app folder, encrypted)
  * Responses you downloaded with personal data showing (your Downloads folder, NOT encrypted)
  * Whatever you last copied (the clipboard)

Downloads are remembered by name and fingerprint (download-log.json, encrypted) so they can be found and deleted
later; only a file whose contents still match exactly what the app gave you is deleted, never anything else.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import storage, support, vault
from .config import Settings, app_home

log = logging.getLogger(__name__)

DOWNLOAD_LOG = "download-log.json"


def downloads_folder() -> Path:
    """Where the browser saves downloads unless someone changed it (the same on Mac and Windows)."""
    return Path.home() / "Downloads"


def _log_path() -> Path:
    return app_home() / DOWNLOAD_LOG


def _load_log() -> list[dict]:
    try:
        data = json.loads(vault.read_text(_log_path()))
        return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []
    except (OSError, ValueError, vault.VaultError):
        return []


def _save_log(entries: list[dict]) -> None:
    if entries:
        vault.write_text(_log_path(), json.dumps(entries, indent=2))
    else:
        _log_path().unlink(missing_ok=True)


def remember_download(filename: str, data: bytes) -> None:
    """Note a download that has personal data in it, so it can be found and deleted later."""
    entries = _load_log()
    entries.insert(0, {"name": filename, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
                       "when": datetime.now().isoformat(timespec="seconds")})
    try:
        _save_log(entries[:200])
    except OSError as exc:
        log.warning("Could not note the download %s: %s", filename, exc)


def _downloaded_files() -> list[Path]:
    """Downloads with personal data that are still in the Downloads folder, unchanged.
    The browser may have renamed them ("Get user (1).json"), so names like that are checked too."""
    folder, found = downloads_folder(), []
    if not folder.is_dir():
        return found
    for entry in _load_log():
        name = Path(str(entry.get("name", "")))
        if not name.name:
            continue
        for path in folder.glob(f"{glob_escape(name.stem)}*{glob_escape(name.suffix)}"):
            try:
                if path.is_file() and path not in found and path.stat().st_size == entry.get("size") \
                        and hashlib.sha256(path.read_bytes()).hexdigest() == entry.get("sha256"):
                    found.append(path)
            except OSError:
                continue
    return found


def glob_escape(text: str) -> str:
    return "".join(f"[{ch}]" if ch in "*?[]" else ch for ch in text)


@dataclass
class Place:
    label: str
    path: Path
    count: int  # files (0 = nothing there)


def places(settings: Settings) -> list[Place]:
    """Where personal data is kept on this computer right now."""
    results = sorted(settings.results_path.glob("*.csv"))
    out = [
        Place("Recent lookups", support.recent_path(), int(support.recent_path().exists())),
        Place("Saved Bulk Runner results", settings.results_path, len(results)),
        Place("Request bodies with personal data", storage.bodies_path(), int(storage.bodies_path().exists())),
        Place("Downloaded responses with personal data", downloads_folder(), len(_downloaded_files())),
    ]
    return out


def delete_all(settings: Settings) -> list[str]:
    """Delete every place above. Returns what couldn't be deleted (e.g. a file open in another app)."""
    problems: list[str] = []
    targets = [support.recent_path(), storage.bodies_path(), *settings.results_path.glob("*.csv"), *_downloaded_files()]
    for path in targets:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            problems.append(f"{path}: {exc}")
    if not problems:
        _log_path().unlink(missing_ok=True)
    return problems
