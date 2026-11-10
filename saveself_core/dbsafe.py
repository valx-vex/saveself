"""Safe handling of a Hermes ``state.db``: backup, work copy, swap, restore.

Every step either proves what it did or stops with a ``SafetyError``. Nothing
here writes to the live database except the final swap, and the swap only
happens when the live file is still byte-identical to the one that was backed
up. Copies go through SQLite's own backup API, so a pending write-ahead log is
included instead of silently dropped. A copy is written under a ``.partial``
name and only gets its real name once it has been checked, so an interrupted
copy can never pass for a backup.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import stat
import time
from pathlib import Path
from typing import Dict, List

SIDE_SUFFIXES = ("-wal", "-shm", "-journal")
# Tables whose row ids must all survive an import. Full-text index tables are
# left out on purpose: SQLite merges their segments and their counts go down.
PRESERVED_TABLES = ("sessions", "messages")


class SafetyError(RuntimeError):
    """A step could not be proven safe. Nothing after it ran."""


class PostSwapError(SafetyError):
    """The swap itself happened; a check after it failed. The backup is the way back."""


def stamp() -> str:
    """A name part that two runs in the same second still do not share."""
    now = time.time()
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1_000_000) % 1_000_000:06d}"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def real_path(path: Path) -> Path:
    """The file a path really names: SQLite keeps side files next to the target of a link."""
    return Path(os.path.realpath(path))


def file_mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def side_files(db: Path) -> List[Path]:
    """The SQLite side files that belong to *db* and exist right now."""
    return [db.with_name(db.name + s) for s in SIDE_SUFFIXES if db.with_name(db.name + s).exists()]


# Measured on 10/11/2026 on a whole 1.4 GB transcript: the store grows by 0.46 byte
# per transcript byte (images are replaced by a pointer, not stored). Counted as 1
# to be safe. While a session is imported, its rollback journal briefly holds about
# twice what is added; then the finished copy carries the growth once more. The
# worst moment is backup + work copy + journal, or backup + work copy + finished
# copy: at most three times the store plus three times the transcripts.
GROWTH_PER_TRANSCRIPT_BYTE = 3


def room_needed(db: Path, transcripts: int = 0) -> int:
    """Bytes an import needs next to *db*: a backup, a work copy that grows, and the
    finished copy, plus a margin."""
    size = db.stat().st_size + sum(f.stat().st_size for f in side_files(db))
    return 3 * size + GROWTH_PER_TRANSCRIPT_BYTE * transcripts + 512 * 1024 * 1024


def room_free(db: Path) -> int:
    return shutil.disk_usage(db.parent).free


def _uri_read_only(path: Path) -> str:
    # The path must be percent-encoded: a raw '#' or '?' would end the path part of
    # the URI, and SQLite would open (and create) a different, empty file.
    return Path(path).resolve().as_uri() + "?mode=ro"


def _open_read_only(path: Path) -> sqlite3.Connection:
    if not Path(path).is_file():
        raise SafetyError(f"{path} is not a file")
    try:
        return sqlite3.connect(_uri_read_only(path), uri=True)
    except sqlite3.Error as exc:
        raise SafetyError(f"cannot open {path} read-only ({type(exc).__name__})") from None


def _open(path: Path, own: bool) -> sqlite3.Connection:
    """Read-only for a store we do not own; a normal connection for our own copies,
    so closing it leaves no -wal/-shm behind."""
    if not own:
        return _open_read_only(path)
    if not Path(path).is_file():
        raise SafetyError(f"{path} is not a file")
    try:
        return sqlite3.connect(str(path))
    except sqlite3.Error as exc:
        raise SafetyError(f"cannot open {path} ({type(exc).__name__})") from None


def journal_mode(path: Path) -> str:
    conn = _open_read_only(path)
    try:
        return str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
    except sqlite3.Error as exc:
        raise SafetyError(
            f"cannot read {path} ({type(exc).__name__}): a Hermes process may have died mid-write. "
            "Open Hermes once and quit it, or run `hermes doctor`") from None
    finally:
        conn.close()


def set_journal_mode(path: Path, mode: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(f"PRAGMA journal_mode={mode}")
    finally:
        conn.close()


def check_integrity(path: Path, own: bool = False) -> None:
    conn = _open(path, own)
    try:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.Error as exc:
        raise SafetyError(f"integrity check could not run on {path} ({type(exc).__name__})") from None
    finally:
        conn.close()
    if result != "ok":
        raise SafetyError(f"integrity check failed on {path}")


def table_counts(path: Path, own: bool = False) -> Dict[str, int]:
    """Row count per table: numbers only, never content."""
    conn = _open(path, own)
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {n: conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}
    except sqlite3.Error as exc:
        raise SafetyError(f"cannot count rows in {path} ({type(exc).__name__})") from None
    finally:
        conn.close()


def require_session_store(path: Path) -> None:
    """A Hermes session store has a sessions table. An empty file is a valid SQLite
    database with no tables, which is exactly what an interrupted copy leaves."""
    if path.stat().st_size == 0 or "sessions" not in table_counts(path):
        raise SafetyError(f"{path} is not a Hermes session store (no sessions table)")


def _create_private(path: Path, mode: int) -> None:
    """Create *path* empty with *mode*, refusing to follow or overwrite anything."""
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), mode)
    except FileExistsError:
        raise SafetyError(f"{path} already exists; nothing was overwritten") from None
    os.close(fd)


def snapshot(src: Path, dst: Path, mode: int = 0o600) -> None:
    """Write a consistent copy of *src* to *dst* with SQLite's backup API.

    The copy is built under ``<dst>.partial`` and renamed to *dst* only after it
    passed its checks. Refuses to overwrite anything, checks that *src* did not
    change while it was copied, and that the copy holds the same rows.
    """
    if dst.exists():
        raise SafetyError(f"{dst} already exists; nothing was overwritten")
    partial = dst.with_name(dst.name + ".partial")
    _create_private(partial, mode)
    before = sha256_file(src)
    source = _open_read_only(src)
    try:
        target = sqlite3.connect(str(partial))
        try:
            source.backup(target)
        finally:
            target.close()
    except sqlite3.Error as exc:
        raise SafetyError(f"copy of {src} failed ({type(exc).__name__}); the unfinished copy is {partial}") from None
    finally:
        source.close()
    if sha256_file(src) != before:
        raise SafetyError(f"{src} changed during the copy: is Hermes still running? (unfinished copy: {partial})")
    check_integrity(partial, own=True)
    if table_counts(partial, own=True) != table_counts(src):
        raise SafetyError(f"the copy {partial} does not hold the same rows as {src}")
    os.chmod(partial, mode)
    os.replace(partial, dst)


def missing_rows(before: Path, after: Path) -> Dict[str, int]:
    """How many row ids of each preserved table in *before* are absent from *after*."""
    conn = sqlite3.connect(":memory:", uri=True)
    try:
        conn.execute("ATTACH DATABASE ? AS b", (_uri_read_only(before),))
        conn.execute("ATTACH DATABASE ? AS a", (_uri_read_only(after),))
        out = {}
        for table in PRESERVED_TABLES:
            has_b = conn.execute("SELECT 1 FROM b.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
            if not has_b:
                continue
            has_a = conn.execute("SELECT 1 FROM a.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
            if not has_a:
                out[table] = conn.execute(f'SELECT COUNT(*) FROM b."{table}"').fetchone()[0]
                continue
            # NOT EXISTS, not NOT IN: one NULL id in the copy would make NOT IN match nothing.
            out[table] = conn.execute(
                f'SELECT COUNT(*) FROM b."{table}" AS x WHERE x.id IS NULL '
                f'OR NOT EXISTS (SELECT 1 FROM a."{table}" AS y WHERE y.id = x.id)').fetchone()[0]
        return out
    except sqlite3.Error as exc:
        raise SafetyError(f"could not compare {before} and {after} ({type(exc).__name__})") from None
    finally:
        conn.close()


def finalize(work: Path, ready: Path, mode: int = 0o600) -> None:
    """Write the finished work copy into one self-contained file, *ready*.

    The importer leaves the work copy in WAL mode, with rows still in its
    ``-wal``. Moving the main file alone would lose them, so the file that gets
    swapped in is a fresh copy made through the backup API, which carries the
    WAL content. Its journal mode is set to DELETE so no side file is left;
    the swap gives the live store's own mode back.
    """
    snapshot(work, ready, mode)
    conn = sqlite3.connect(str(ready))
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
    finally:
        conn.close()
    if side_files(ready):
        raise SafetyError(f"{ready} still has side files after finalizing")
    check_integrity(ready, own=True)


def move_aside(db: Path, target: Path) -> List[Path]:
    """Rename *db* and its side files to *target*, without opening anything.

    Side files keep the names SQLite looks for next to the new main file
    (``<target>-wal``, ``<target>-journal``), so the kept store still opens with
    its last writes, or rolls back an unfinished one, exactly as it would have.
    """
    moved: List[Path] = []
    for suffix in SIDE_SUFFIXES:
        side = db.with_name(db.name + suffix)
        if side.exists():
            dest = target.with_name(target.name + suffix)
            if dest.exists():
                raise SafetyError(f"{dest} already exists; nothing was moved")
            os.replace(side, dest)
            moved.append(dest)
    if target.exists():
        raise SafetyError(f"{target} already exists; nothing was moved")
    os.replace(db, target)
    return [target, *moved]


def swap_in(ready: Path, live: Path, expected_sha: str, park_suffix: str, restore_mode: str = "") -> List[Path]:
    """Put *ready* in place of *live*, atomically.

    Only if *live* still has the hash it had when it was backed up, and its
    write-ahead log is empty. The live store's side files are moved aside first
    (renamed with *park_suffix*, never deleted): they belong to the old file,
    and SQLite must not replay an old log onto the new one. Raises
    ``PostSwapError`` when something fails after the swap itself happened.
    """
    if not live.exists():
        raise SafetyError(f"{live} is gone; nothing was swapped")
    if sha256_file(live) != expected_sha:
        raise SafetyError(f"{live} changed since it was backed up; nothing was swapped")
    wal = live.with_name(live.name + "-wal")
    if wal.exists() and wal.stat().st_size > 0:
        raise SafetyError(
            f"{wal} is not empty: some Hermes process did not close cleanly. "
            "Open Hermes once, quit it, run `hermes doctor`, and never delete the WAL yourself; nothing was swapped")
    if side_files(ready):
        raise SafetyError(f"{ready} still has side files; finalize it first; nothing was swapped")
    check_integrity(ready, own=True)
    parked: List[Path] = []
    for side in side_files(live):
        target = side.with_name(side.name + park_suffix)
        if target.exists():
            raise SafetyError(f"{target} already exists; nothing was swapped")
        os.replace(side, target)
        parked.append(target)
    os.replace(ready, live)
    try:
        if restore_mode and restore_mode != "delete":
            set_journal_mode(live, restore_mode)  # give Hermes back the journal mode it had
        check_integrity(live, own=True)
    except (SafetyError, sqlite3.Error, OSError) as exc:
        raise PostSwapError(f"after the swap: {exc}") from None
    return parked
