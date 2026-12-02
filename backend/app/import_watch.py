"""Automatic import of the exports that land in a watched folder.

Scheduled exports (Meta, Google Takeout) can be delivered to Google Drive;
when Drive is synced locally or to a NAS, the app imports them by itself.
Each file is read once: its size and modification time are remembered.
"""

import logging
import os
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from .archive_import import find_importable_files, identify_loose_file
from .database import get_db

load_dotenv(Path(__file__).parent.parent / ".env")

logger = logging.getLogger("tousmeslikes")

WATCH_PATH = Path(os.environ["IMPORT_WATCH_PATH"]) if os.getenv("IMPORT_WATCH_PATH") else None
SCAN_INTERVAL = 6 * 3600  # seconds
FIRST_SCAN_DELAY = 60  # seconds after startup
SETTLE_TIME = 10 * 60  # seconds: files still being synced are left for the next scan

_lock = threading.Lock()
_state = {
    "path": str(WATCH_PATH) if WATCH_PATH else None,
    "running": False,
    "last_scan": None,
    "error": None,
    "files": [],  # files imported by the last scan that found something
}


def get_status() -> dict:
    with _lock:
        return {**_state, "files": list(_state["files"])}


def _ensure_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS watched_files (
               path TEXT PRIMARY KEY,
               size INTEGER,
               mtime REAL,
               imported INTEGER,
               scanned_at TEXT
           )"""
    )


def _new_files(conn) -> list[Path]:
    """Files of the watched folder not read yet (or changed since), and done syncing."""
    seen = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT path, size, mtime FROM watched_files")}
    now = time.time()
    files = []
    for f in sorted(WATCH_PATH.rglob("*")):
        if not f.is_file() or f.name.startswith("."):
            continue
        st = f.stat()
        if now - st.st_mtime < SETTLE_TIME:
            continue
        if seen.get(str(f)) != (st.st_size, st.st_mtime):
            files.append(f)
    return files


def _sources(f: Path):
    """Yield (path, parser_id, text) for what a parser can read in this file."""
    rel = f.relative_to(WATCH_PATH).as_posix()
    if f.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(f) as zf:
                for path, parser_id, text in find_importable_files(zf, f.name):
                    yield f"{rel}/{path}", parser_id, text
        except zipfile.BadZipFile:
            logger.warning(f"[watch] Not a valid zip, skipped: {f}")
        return
    found = identify_loose_file(rel, WATCH_PATH.name, f.stat().st_size, f.read_bytes)
    if found:
        yield (rel, *found)


def scan(import_sources) -> dict:
    """Import new files of the watched folder.

    import_sources(sources) does the actual import of (path, parser_id, text)
    tuples and returns (inserted_ids, file_results).
    """
    if WATCH_PATH is None:
        return get_status()
    with _lock:
        if _state["running"]:
            return {**_state}
        _state.update(running=True, error=None)

    files_done = []
    try:
        if not WATCH_PATH.is_dir():
            raise OSError(f"Dossier introuvable : {WATCH_PATH}")
        conn = get_db()
        _ensure_table(conn)
        new = _new_files(conn)
        logger.info(f"[watch] {len(new)} new file(s) in {WATCH_PATH}")
        for f in new:
            st = f.stat()
            inserted_ids, results = import_sources(_sources(f))
            files_done += results
            conn.execute(
                "INSERT OR REPLACE INTO watched_files (path, size, mtime, imported, scanned_at) VALUES (?, ?, ?, ?, ?)",
                (str(f), st.st_size, st.st_mtime, len(inserted_ids), datetime.now().isoformat(timespec="seconds")),
            )
            conn.commit()
        conn.close()
    except OSError as e:
        logger.warning(f"[watch] Scan failed: {e}")
        with _lock:
            _state["error"] = str(e)
    finally:
        with _lock:
            _state.update(running=False, last_scan=datetime.now().isoformat(timespec="seconds"))
            if files_done:
                _state["files"] = files_done
    return get_status()


def start(import_sources):
    """Scan shortly after startup, then every SCAN_INTERVAL, in a background thread."""
    if WATCH_PATH is None:
        return

    def loop():
        time.sleep(FIRST_SCAN_DELAY)
        while True:
            scan(import_sources)
            time.sleep(SCAN_INTERVAL)

    threading.Thread(target=loop, daemon=True).start()
    logger.info(f"[watch] Watching {WATCH_PATH} for new exports")
