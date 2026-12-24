"""What was read, made easy to look at: a small index beside the transcripts, so that a person can find one sentence.

The transcripts are the truth; this index is only a way in. It can be thrown away at any time and is made again. It
holds the same private words, so it is readable by its owner alone, like the folder it sits in.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from pathlib import Path
from typing import Iterator, List, Optional

INDEX = ".library.sqlite"
SIDE = "outside-the-thread"
OPEN, CLOSE = "\x02", "\x03"  # around a found word, in an excerpt: the page turns them into a mark
_WORD = re.compile(r"\w+", re.UNICODE)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS conv(
  id INTEGER PRIMARY KEY, source TEXT, folder TEXT, file TEXT, sig TEXT, title TEXT, first TEXT, last TEXT,
  yours INTEGER, theirs INTEGER, UNIQUE(folder, file));
CREATE VIRTUAL TABLE IF NOT EXISTS msg USING fts5(
  text, conv UNINDEXED, n UNINDEXED, role UNINDEXED, at UNINDEXED, tokenize="unicode61 remove_diacritics 2");
"""


def words_of(message) -> str:
    """The words of one message, as they were written: text blocks only (no thinking, no tool)."""
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n\n".join(b["text"] for b in content
                       if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))


def records(file: Path) -> Iterator[dict]:
    """What the two of you said, in the order of the file. A line that cannot be read is passed over."""
    with open(file, encoding="utf-8", errors="replace", newline="\n") as lines:
        for line in lines:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("type") in ("user", "assistant"):
                text = words_of(r.get("message"))
                if text.strip():
                    yield {"role": r["type"], "text": text, "at": r.get("timestamp") or ""}


class Library:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.elsewhere = {}  # a source whose transcripts stay where they are, such as Claude Code's own folder
        self._lock = threading.Lock()
        self._db: Optional[sqlite3.Connection] = None

    def _open(self) -> sqlite3.Connection:
        if self._db is None:
            path = self.root / INDEX
            os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
            self._db = sqlite3.connect(path, check_same_thread=False)
            self._db.executescript(_SCHEMA)
        return self._db

    def _folders(self) -> List[tuple]:
        """Each source and the folder its transcripts are in."""
        ours = sorted(p for p in self.root.iterdir() if p.is_dir() and not p.name.startswith(".")) if self.root.is_dir() else []
        return [(p.name, p) for p in ours if p.name not in self.elsewhere] + sorted(self.elsewhere.items())

    def _titles(self, folder: Path) -> dict:
        try:
            entries = json.loads((folder / SIDE / "conversations.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {e["file"]: e.get("name") or e.get("title") or "" for e in entries
                if isinstance(e, dict) and isinstance(e.get("file"), str)} if isinstance(entries, list) else {}

    def refresh(self) -> None:
        """Bring the index up to the files that are there now. Only what changed is read again."""
        with self._lock:
            if not self.root.is_dir() or not self._folders():
                return
            db = self._open()
            known = {(r[0], r[1]): (r[2], r[3]) for r in db.execute("SELECT folder, file, sig, id FROM conv")}
            seen = set()
            for source, folder in self._folders():
                titles = self._titles(folder)
                for f in sorted(folder.glob("-*/*.jsonl")):
                    if f.parent.name.endswith("-alternate-takes"):
                        continue
                    try:
                        st = f.stat()
                    except OSError:
                        continue
                    key = (source, f"{f.parent.name}/{f.name}")
                    sig = f"{st.st_size}:{st.st_mtime_ns}"
                    seen.add(key)
                    if key in known:
                        if known[key][0] == sig:
                            continue
                        self._forget(db, known[key][1])
                    self._add(db, source, key[1], sig, f, titles.get(f.name, ""))
            for key, (_, cid) in known.items():
                if key not in seen:
                    self._forget(db, cid)
            db.commit()

    @staticmethod
    def _forget(db, cid) -> None:
        db.execute("DELETE FROM msg WHERE conv = ?", (cid,))
        db.execute("DELETE FROM conv WHERE id = ?", (cid,))

    @staticmethod
    def _add(db, source, name, sig, file, title) -> None:
        said = list(records(file))
        if not said:
            return
        dates = [r["at"] for r in said if r["at"] and not r["at"].startswith("1970-")]
        cid = db.execute(
            "INSERT INTO conv(source, folder, file, sig, title, first, last, yours, theirs) VALUES (?,?,?,?,?,?,?,?,?)",
            (source, source, name, sig, title, min(dates, default=""), max(dates, default=""),
             sum(r["role"] == "user" for r in said), sum(r["role"] == "assistant" for r in said))).lastrowid
        db.executemany("INSERT INTO msg(text, conv, n, role, at) VALUES (?,?,?,?,?)",
                       ((r["text"].encode("utf-8", "replace").decode("utf-8"), cid, n, r["role"], r["at"])
                        for n, r in enumerate(said)))

    def _rows(self, sql, args=()) -> List[sqlite3.Row]:
        with self._lock:
            if not (self.root / INDEX).exists():
                return []
            db = self._open()
            db.row_factory = sqlite3.Row
            try:
                return db.execute(sql, args).fetchall()
            finally:
                db.row_factory = None

    def totals(self) -> List[dict]:
        """For each place read: how many conversations, how many messages, from when to when."""
        return [dict(r) for r in self._rows(
            "SELECT source, count(*) AS conversations, sum(yours + theirs) AS messages, "
            "min(nullif(first,'')) AS first, max(nullif(last,'')) AS last FROM conv GROUP BY source ORDER BY source")]

    def conversations(self, source: str = "", skip: int = 0, take: int = 60) -> List[dict]:
        where, args = ("WHERE source = ?", [source]) if source else ("", [])
        return [dict(r) for r in self._rows(
            f"SELECT id, source, title, first, last, yours + theirs AS messages, file FROM conv {where} "
            "ORDER BY last DESC, id LIMIT ? OFFSET ?", (*args, take, skip))]

    def search(self, wanted: str, take: int = 40) -> List[dict]:
        """The messages that hold this sentence. First the words side by side; if nothing, the words anywhere."""
        words = _WORD.findall(wanted)
        if not words:
            return []
        for ask in ('"' + " ".join(words) + '"', " ".join(f'"{w}"' for w in words[:-1]) + f' "{words[-1]}"*'):
            found = self._rows(
                "SELECT msg.conv AS id, msg.n AS n, msg.role AS role, msg.at AS at, conv.title AS title, conv.source AS source, "
                f"snippet(msg, 0, '{OPEN}', '{CLOSE}', '…', 28) AS excerpt FROM msg JOIN conv ON conv.id = msg.conv "
                "WHERE msg MATCH ? ORDER BY msg.at LIMIT ?", (ask, take))
            if found:
                return [dict(r) for r in found]
        return []

    def read(self, cid: int, start: int = 0, take: int = 80) -> Optional[dict]:
        head = self._rows("SELECT id, source, title, first, last, yours + theirs AS messages FROM conv WHERE id = ?", (cid,))
        if not head:
            return None
        said = self._rows("SELECT n, role, at, text FROM msg WHERE conv = ? AND n >= ? ORDER BY n LIMIT ?", (cid, start, take))
        return {**dict(head[0]), "said": [dict(r) for r in said]}

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None
