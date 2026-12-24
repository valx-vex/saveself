"""Read Hermes's session store and write the conversations as Claude Code transcripts, the shape in the middle.

The store is opened read-only, through SQLite alone: Hermes does not have to be installed, stopped, or willing. One
transaction covers the whole read, so a Hermes that is writing meanwhile gives one consistent picture.

What comes out: every session that holds a word, the text of both sides, the reasoning, the tool calls and their
results, the dates, the place of a compaction. What SAVESELF itself had added at the import (the opening line, the
stand-in replies) stays behind: nobody said it. Messages you had undone in Hermes are not in the conversation; they
are kept beside it, in ``outside-the-thread/``. Everything left out is counted.
"""
from __future__ import annotations

import collections
import json
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from . import transcripts as t
from .folder import merge_index

SOURCE = "hermes"
TRANSCRIPTS_DIR = "-" + SOURCE
CWD = "/hermes"
JSON_PREFIX = "\x00json:"  # how Hermes marks a content that is a list or an object
# What the import wrote in its own name (saveself_core/importer): never something somebody said.
OPENER_START = "[Imported from Claude Code by SAVESELF:"
STAND_IN_REPLY = "[SAVESELF: no result was recorded for this tool call in the Claude Code transcript.]"
TOOL_ERROR_MARK = "[tool error]\n"
OUR_ID = re.compile(r"session_\d{8}_\d{6}_[0-9a-f]{12}")  # what the importer names a session; Hermes never does
SESSION_COLUMNS = ("id", "source", "model", "model_config", "title", "started_at", "ended_at", "parent_session_id")
MESSAGE_COLUMNS = ("id", "role", "content", "tool_call_id", "tool_calls", "tool_name", "timestamp", "reasoning",
                   "reasoning_content", "active", "compacted")


def _open(store: Path) -> sqlite3.Connection:
    store = Path(store).expanduser()
    if not store.is_file():
        raise t.PlainError("no session store there: point --state-db at the state.db of your Hermes")
    conn = sqlite3.connect(f"file:{quote(str(store.resolve()))}?mode=ro", uri=True, isolation_level=None)
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if not {"sessions", "messages"} <= tables:
            raise t.PlainError("that file is not a Hermes session store")
        conn.execute("BEGIN")
        return conn
    except sqlite3.DatabaseError:
        conn.close()
        raise t.PlainError("that file is not a Hermes session store, or it cannot be read")
    except BaseException:
        conn.close()
        raise


def _select(conn: sqlite3.Connection, table: str, wanted: tuple) -> str:
    """The wanted columns, NULL standing in for one an older or a newer Hermes does not have."""
    present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    return ", ".join(c if c in present else f"NULL AS {c}" for c in wanted)


def _json(text: Any, default: Any) -> Any:
    try:
        return json.loads(text) if isinstance(text, str) and text else default
    except ValueError:
        return default


def _said(content: Any, counts: collections.Counter) -> str:
    """The text of a row. Hermes keeps a message with a picture as a list: its words are kept, its pictures counted."""
    if isinstance(content, bytes):
        content = content.decode("utf-8", "replace")
    if content is None:
        return ""
    if not isinstance(content, str):
        return str(content)
    if not content.startswith(JSON_PREFIX):
        return content
    value = _json(content[len(JSON_PREFIX):], None)
    if not isinstance(value, list):
        return content[len(JSON_PREFIX):]
    parts = []
    for part in value:
        if isinstance(part, str):
            parts.append(part)
        elif isinstance(part, dict) and isinstance(part.get("text"), str):
            parts.append(part["text"])
        else:
            counts["pictures and files left in Hermes"] += 1
    return "\n\n".join(p for p in parts if p)


def _calls(row: sqlite3.Row) -> List[Dict[str, Any]]:
    calls = []
    for call in _json(row["tool_calls"], []) or []:
        if not isinstance(call, dict):
            continue
        function = call.get("function") if isinstance(call.get("function"), dict) else {}
        arguments = function.get("arguments")
        given = _json(arguments, None) if isinstance(arguments, str) else arguments
        # Claude Code wants an object; arguments that are not one are kept whole, under a name that says what they are
        calls.append({"type": "tool_use", "id": call.get("id") or "", "name": function.get("name") or "unknown_tool",
                      "input": given if isinstance(given, dict) else {} if arguments in (None, "") else {"arguments": arguments}})
    return calls


class _Writer:
    """The records of one conversation, linked one after the other, with ids that are the same on every run."""

    def __init__(self, session_id: str, basis: str, model: str):
        self.session_id, self.basis, self.model = session_id, basis, model
        self.records: List[Dict[str, Any]] = []

    def add(self, kind: str, row: sqlite3.Row, **fields: Any) -> Dict[str, Any]:
        rank = len(self.records)
        record = {"type": kind, "uuid": str(uuid.uuid5(t.NAMESPACE, f"{self.basis}:{rank}")),
                  "parentUuid": self.records[-1]["uuid"] if self.records else None, "timestamp": t.iso(row["timestamp"]),
                  "sessionId": self.session_id, "isSidechain": False, "cwd": CWD,
                  "saveself": {"from": SOURCE, "id": str(row["id"])}}
        record.update(fields)
        self.records.append(record)
        return record

    def assistant(self, row: sqlite3.Row, blocks: List[Dict[str, Any]]) -> None:
        name = "msg_" + uuid.uuid5(t.NAMESPACE, f"{self.basis}:msg:{len(self.records)}").hex[:24]
        self.add("assistant", row, message={"role": "assistant", "id": name, "model": self.model, "content": blocks})


def _conversation(rows: List[sqlite3.Row], imported: bool, writer: _Writer, counts: collections.Counter) -> List[Dict[str, Any]]:
    """Fill *writer* with the conversation of *rows*; return the messages that had been undone."""
    undone: List[Dict[str, Any]] = []
    known_calls = set()
    cut_at = None  # the first replayed row after what a compaction put away
    if any(r["compacted"] for r in rows):
        for i, r in enumerate(rows):
            if r["active"] and r["role"] in ("user", "assistant") and not (_said(r["content"], collections.Counter())).startswith(OPENER_START):
                cut_at = i if r["role"] == "user" and _said(r["content"], collections.Counter()).strip() else None
                break
        if cut_at is None:
            counts["compactions whose summary could not be told apart"] += 1
    for i, row in enumerate(rows):
        role, said = row["role"], _said(row["content"], counts)
        if role in ("user", "assistant") and not imported and not row["active"] and not row["compacted"]:
            undone.append({"role": role, "text": said, "timestamp": t.iso(row["timestamp"])})
            continue
        if i == cut_at:
            writer.add("system", row, subtype="compact_boundary", content="Conversation compacted", level="info")
        if role == "user":
            if said.startswith(OPENER_START):
                counts["lines SAVESELF had added at the import"] += 1
            elif said:
                more = {"isCompactSummary": True} if i == cut_at else {}
                writer.add("user", row, message={"role": "user", "content": said}, **more)
                counts["messages"] += 1
        elif role == "assistant":
            thought = _said(row["reasoning"] or row["reasoning_content"], counts)
            calls = _calls(row)
            blocks = ([{"type": "thinking", "thinking": thought, "signature": ""}] if thought else []) + \
                     ([{"type": "text", "text": said}] if said else []) + calls
            known_calls.update(c["id"] for c in calls)
            if blocks:
                writer.assistant(row, blocks)
                counts["messages"] += 1
        elif role == "tool" and row["tool_call_id"] in known_calls:
            if said == STAND_IN_REPLY:
                counts["lines SAVESELF had added at the import"] += 1
                continue
            failed = said.startswith(TOOL_ERROR_MARK)
            result = {"type": "tool_result", "tool_use_id": row["tool_call_id"],
                      "content": said[len(TOOL_ERROR_MARK):] if failed else said}
            if failed:
                result["is_error"] = True
            writer.add("user", row, message={"role": "user", "content": [result]})
            counts["tool results"] += 1
        else:
            # a system row, or a line of the program: kept with its date, as Claude Code keeps its own
            writer.add("system", row, subtype="informational", content=said, level="info", isMeta=True)
            counts["records of the program itself"] += 1
    return undone


def convert(store: Path, out: Path, only: Optional[List[str]] = None) -> Dict[str, Any]:
    """Every session of *store* (or those whose id starts with one of *only*) as transcripts under ``out/-hermes/``."""
    out = Path(out)
    counts: collections.Counter = collections.Counter()
    failed: collections.Counter = collections.Counter()
    by_source: collections.Counter = collections.Counter()
    conn = _open(store)
    try:
        t.check_output(out)
        conn.row_factory = sqlite3.Row
        sessions = conn.execute(f"SELECT {_select(conn, 'sessions', SESSION_COLUMNS)} FROM sessions ORDER BY started_at, id").fetchall()
        columns = _select(conn, "messages", MESSAGE_COLUMNS)
        index, taken = [], set()
        for session in sessions:
            sid = str(session["id"])
            if only and not sid.startswith(tuple(only)):
                continue
            counts["sessions read"] += 1
            crumb = _json(session["model_config"], {})
            crumb = crumb if isinstance(crumb, dict) else {}
            marked = isinstance(crumb.get("original_session_id"), str) and bool(crumb.get("imported_from"))
            imported = marked or bool(OUR_ID.fullmatch(sid))  # Hermes forgets the mark of a session it has opened
            stem = t.safe_stem(crumb["original_session_id"] if marked else sid)
            if stem.lower() in taken:
                stem = t.safe_stem(sid)
            try:
                rows = conn.execute(f"SELECT {columns} FROM messages WHERE session_id = ? ORDER BY id", (session["id"],)).fetchall()
                writer = _Writer(stem, sid, str(session["model"] or "hermes"))
                undone = _conversation(rows, imported, writer, counts)
                text = "".join(t.line_of(r) for r in writer.records)
                has_words = any(r["type"] in ("user", "assistant") for r in writer.records)
            except (sqlite3.DatabaseError, TypeError, ValueError, OverflowError, KeyError) as error:
                failed[type(error).__name__] += 1  # counted by the name of its error, never by its words
                continue
            if not has_words:
                counts["sessions without a word"] += 1
                continue
            if not (out / t.MARKER).is_file():
                t.private_dir(out)
                t.write_whole(out / t.MARKER, "Made by `saveself`. A later export may be converted into this folder again.\n")
            taken.add(stem.lower())
            t.write_whole(t.private_dir(out / TRANSCRIPTS_DIR) / f"{stem}.jsonl", text)
            counts["conversations written"] += 1
            by_source[str(session["source"] or "unknown")] += 1
            if undone:
                counts["messages you had undone, kept beside"] += len(undone)
                t.write_whole(t.private_dir(out / t.SIDE_DIR) / f"undone-{stem}.json", json.dumps(undone, ensure_ascii=False, indent=1))
            dated = [r["timestamp"] for r in writer.records]
            index.append({"source": SOURCE, "file": f"{stem}.jsonl", "conversation_uuid": writer.session_id,
                          "hermes_session_id": sid, "name": str(session["title"] or ""), "summary": "",
                          "created_at": min(dated), "updated_at": max(dated), "model": str(session["model"] or ""),
                          "hermes_source": str(session["source"] or ""), "parent": session["parent_session_id"],
                          "messages_in_thread": sum(1 for r in writer.records if r["type"] in ("user", "assistant"))})
        if index:
            merged = merge_index(out, index)
            t.write_whole(t.private_dir(out / t.SIDE_DIR) / t.INDEX, json.dumps(merged, ensure_ascii=False, indent=1))
    finally:
        conn.close()
    return {"counts": dict(counts), "by_source": dict(by_source), "failed": dict(failed), "folder": str(out)}
