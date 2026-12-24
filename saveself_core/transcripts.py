"""Reading and writing the shape in the middle: a folder of Claude Code transcripts.

Every reader of SAVESELF writes this folder and every way out starts from it::

    <folder>/.saveself-convert                      made by us; a later export may be converted into it again
    <folder>/-<source>/<id>.jsonl                   one conversation, one file
    <folder>/outside-the-thread/conversations.json  the index: titles, dates, files
    <folder>/outside-the-thread/…                   whatever is not something somebody said

A plain ``~/.claude/projects`` folder is read the same way. Standard library only. Nothing here prints, and no error
raised here carries a word of a conversation.
"""
from __future__ import annotations

import collections
import datetime
import json
import uuid
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from .folder import (MARKER, SIDE_DIR, PlainError, _check_output as check_output, _clean, _file_stem,  # noqa: F401
                     _instant as instant, _line, _private_dir, _write_whole as write_whole)

NAMESPACE = uuid.UUID("5a7e5e1f-0c1a-4a5e-9d3e-5a7e5e1f0c1a")
INDEX = "conversations.json"
SUBAGENTS_DIR = "subagents"
ALTERNATE_TAKES = "alternate-takes"


def clean(text: str) -> str:
    """Half an emoji (a lone surrogate) cannot be written as UTF-8: it becomes U+FFFD."""
    return text if text.isascii() else _clean(text)


def safe_stem(name: Any) -> str:
    """A file name made from an id we did not write. Anything but a plain token becomes a short stable hash."""
    return _file_stem(name, {"no id": None})


def line_of(record: Dict[str, Any]) -> str:
    """One record, one line."""
    return _line(record) + "\n"


def private_dir(path: Path) -> Path:
    """The folder, made for the owner alone when it is ours to make. A folder that was already there is left as it is."""
    path = Path(path)
    return path if path.is_dir() else _private_dir(path)


# ── dates ──────────────────────────────────────────────────────────────────

def iso(seconds: float) -> str:
    """An epoch as ISO 8601: milliseconds, or microseconds when the date carries more than milliseconds."""
    micro = round(seconds * 1_000_000)
    when = datetime.datetime.fromtimestamp(0, datetime.timezone.utc) + datetime.timedelta(microseconds=micro)
    fraction = f"{when.microsecond:06d}"
    return when.strftime("%Y-%m-%dT%H:%M:%S.") + (fraction[:3] if fraction.endswith("000") else fraction) + "Z"


# ── finding the conversations ──────────────────────────────────────────────

def conversations(folder: Path) -> List[Path]:
    """Every transcript of a folder, in a stable order. Sub-agents, alternate takes and the side folder are not among them."""
    folder = Path(folder)
    if folder.is_file():
        return [folder]
    if not folder.is_dir():
        raise PlainError("no such folder")
    found = []
    for path in sorted(folder.rglob("*.jsonl")):
        inside = path.relative_to(folder).parts[:-1]
        if any(p in (SIDE_DIR, SUBAGENTS_DIR) or p.endswith(ALTERNATE_TAKES) for p in inside) or not path.is_file():
            continue
        found.append(path)
    return found


def index_of(folder: Path) -> Dict[str, Dict[str, Any]]:
    """The index of a folder by transcript name, ``<source dir>/<file>`` and ``<file>`` alone; {} when there is none."""
    path = Path(folder) / SIDE_DIR / INDEX
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    known: Dict[str, Dict[str, Any]] = {}
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("file"), str):
            known.setdefault(entry["file"].rsplit("/", 1)[-1], entry)
            if isinstance(entry.get("source"), str):
                known[f"-{entry['source']}/{entry['file'].rsplit('/', 1)[-1]}"] = entry
    return known


def title_of(entry: Optional[Dict[str, Any]]) -> str:
    for key in ("title", "name"):
        value = (entry or {}).get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(clean(value).split())[:200]
    return ""


# ── reading one conversation ───────────────────────────────────────────────

def records(path: Path, problems: Optional[collections.Counter] = None) -> Iterator[Dict[str, Any]]:
    """The records of a transcript, one at a time. A line that is not a JSON object is counted, never fatal."""
    with open(path, encoding="utf-8", errors="replace", newline="\n") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except ValueError:
                record = None
            if isinstance(record, dict):
                yield record
            elif problems is not None:
                problems["unreadable lines"] += 1


def _text_of(content: Any, left: collections.Counter) -> str:
    """The text of a tool result."""
    if isinstance(content, str):
        return content
    if content is None:
        return ""
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text") if isinstance(block.get("text"), str) else "")
            elif isinstance(block, dict) and block.get("type") in ("image", "document"):
                left["pictures and files"] += 1
            else:
                parts.append(block if isinstance(block, str) else json.dumps(block, ensure_ascii=False))
        return "\n\n".join(p for p in parts if p)
    return json.dumps(content, ensure_ascii=False)


def turns(path: Path, left: Optional[collections.Counter] = None) -> List[Dict[str, Any]]:
    """What was said in a conversation, in the order of the file.

    Each turn is ``{"who", "text", "thinking", "calls", "at", "model", "id"}``. ``who`` is ``user``, ``assistant``,
    ``tool`` (the result of a call, with ``call_id`` and ``error``), ``summary`` (the summary a compaction left) or
    ``compaction`` (the place of the cut). The records Claude Code writes for one answer make one turn, as the import
    does. What is not a word of the conversation is counted in ``left`` by kind, never dropped in silence."""
    left = left if left is not None else collections.Counter()
    out: List[Dict[str, Any]] = []
    open_answers: Dict[str, Dict[str, Any]] = {}
    answered = set()

    def turn(who: str, record: Dict[str, Any], **more: Any) -> Dict[str, Any]:
        origin = record.get("saveself") if isinstance(record.get("saveself"), dict) else {}
        made = {"who": who, "text": "", "thinking": "", "calls": [], "at": record.get("timestamp"),
                "id": origin.get("id") or record.get("uuid"), "model": None}
        made.update(more)
        out.append(made)
        return made

    for record in records(path, left):
        kind = record.get("type")
        if kind == "attachment":
            attachment = record.get("attachment")
            if isinstance(attachment, dict) and attachment.get("type") == "queued_command":
                record = dict(record, message={"role": "user", "content": attachment.get("prompt")})
                kind = "user"
        if kind == "system" and record.get("subtype") == "compact_boundary":
            turn("compaction", record)
            open_answers.clear()
            continue
        if kind not in ("user", "assistant"):
            left["records of the program itself"] += 1
            continue
        if record.get("isSidechain") is True:
            left["records of a sub-agent"] += 1
            continue
        if record.get("isMeta") is True:
            left["records of the program itself"] += 1
            continue
        message = record.get("message")
        if not isinstance(message, dict):
            left["empty records"] += 1
            continue
        content = message.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content if isinstance(content, list) else []
        texts, thoughts, calls = [], [], []
        for block in blocks:
            b = block.get("type") if isinstance(block, dict) else None
            if isinstance(block, str):
                texts.append(block)
            elif b == "text":
                texts.append(block.get("text") if isinstance(block.get("text"), str) else "")
            elif b == "thinking":
                thoughts.append(block.get("thinking") if isinstance(block.get("thinking"), str) else "")
            elif b == "tool_use":
                calls.append({"id": block.get("id"), "name": block.get("name") or "", "input": block.get("input") or {}})
            elif b == "tool_result":
                answered.add(block.get("tool_use_id"))
                turn("tool", record, text=_text_of(block.get("content"), left), call_id=block.get("tool_use_id"),
                     error=block.get("is_error") is True)
            elif b == "redacted_thinking":
                left["thoughts the vendor had encrypted"] += 1
            elif b in ("image", "document"):
                left["pictures and files"] += 1
            else:
                left["blocks of an unknown kind"] += 1
        texts, thoughts = [t for t in texts if t], [t for t in thoughts if t]
        if not (texts or thoughts or calls):
            continue
        if kind == "user":
            turn("summary" if record.get("isCompactSummary") is True else "user", record, text="\n\n".join(texts))
            continue
        key = message.get("id") if isinstance(message.get("id"), str) else None
        held = open_answers.get(key) if key else None
        if held is not None and texts and any(c["id"] in answered for c in held["calls"]):
            held = None  # said after the result of one of its calls: a turn of its own
        if held is None:
            held = turn("assistant", record, model=message.get("model"), parts=[], thoughts=[])
            if key:
                open_answers[key] = held
        held["parts"] += texts
        held["thoughts"] += thoughts
        held["calls"] += calls
    for made in out:
        if made["who"] == "assistant":
            made["text"], made["thinking"] = "\n\n".join(made.pop("parts")), "\n\n".join(made.pop("thoughts"))
    return out
