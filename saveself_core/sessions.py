"""What the readers of coding-agent sessions share (Codex, Gemini CLI): one file is one session, one record per
message with its identity, the same files give the same bytes, and only counts are ever printed."""
import collections
import json
import uuid
from pathlib import Path

from .folder import (MARKER, SIDE_DIR, NotAnExport, describe, merge_index, _check_output, _file_stem, _instant, _iso,
                     _line, _private_dir, _tally, _write_whole)


class Thread:
    """The Claude Code records of one session, oldest first."""

    def __init__(self, source, namespace):
        self.source, self.namespace = source, namespace
        self.session, self.records, self.aside, self.left = "", [], [], collections.Counter()
        self._last = None

    def add(self, role, content, timestamp, origin, model=None):
        self._last = _instant(timestamp) or self._last
        rank = f"{self.session}:{len(self.records)}"
        message = {"role": role, "content": content}
        if role == "assistant":
            message = {"role": role, "id": "msg_" + uuid.uuid5(self.namespace, "msg:" + rank).hex[:24],
                       "model": model or self.source, "content": content}
        self.records.append({
            "type": role, "uuid": str(uuid.uuid5(self.namespace, rank)),
            "parentUuid": self.records[-1]["uuid"] if self.records else None,
            "timestamp": _iso(self._last) if self._last else "1970-01-01T00:00:00.000Z", "sessionId": self.session,
            "isSidechain": False, "cwd": f"/{self.source}/{self.source}", "message": message,
            "saveself": {"from": self.source, "id": origin or f"message-{len(self.records)}"}})


def write_sessions(source_name, files, convert, out, uuids=None):
    """``convert(path)`` gives a Thread. Write them all into ``out`` and return the counts."""
    out = Path(out)
    _check_output(out)
    made = {}

    def create(*parts):
        if "out" not in made:
            made["out"] = _private_dir(out)
            _write_whole(out / MARKER, "Made by `saveself convert`. A later export may be converted into this folder again.\n")
        key = "/".join(parts)
        if key not in made:
            made[key] = _private_dir(out.joinpath(*parts))
        return made[key]

    summary = {"read": 0, "selected": 0, "written": 0, "indexed": 0, "empty": 0, "failed": collections.Counter(),
               "not_read": collections.Counter(), "write_failed": None, "messages_in_thread": 0, "alternate_takes": 0,
               "duplicates_skipped": 0, "kept_aside": 0, "left_out": collections.Counter(), "first_day": None,
               "last_day": None}
    index, seen = [], {}
    for path in files:
        summary["read"] += 1
        try:
            thread = convert(path)
            stem = _file_stem(thread.session)
            text = "".join(_line(r) + "\n" for r in thread.records)
        except CannotRead as error:
            summary["not_read"][str(error)] += 1
            continue
        except Exception as error:  # one broken session is counted by the name of its error, the others go on
            summary["failed"][type(error).__name__] += 1
            continue
        if uuids and not thread.session.startswith(tuple(uuids)):
            continue
        summary["selected"] += 1
        records = thread.records
        if not records:
            summary["left_out"].update(thread.left)
            summary["empty"] += 1
            continue
        base, n = stem, 2
        while stem.lower() in seen and seen[stem.lower()] != text:
            stem, n = f"{base}-{n}", n + 1
        if stem.lower() in seen:  # the same session kept twice (plain and compressed)
            summary["duplicates_skipped"] += 1
            continue
        seen[stem.lower()] = text
        summary["left_out"].update(thread.left)
        try:
            _write_whole(create(f"-{source_name}") / f"{stem}.jsonl", text)
            if thread.aside:
                _write_whole(create(SIDE_DIR) / f"{stem}.json", json.dumps(thread.aside, ensure_ascii=False, indent=1))
                summary["kept_aside"] += len(thread.aside)
        except OSError as error:
            summary["write_failed"] = type(error).__name__
            break
        summary["written"] += 1
        summary["messages_in_thread"] += len(records)
        for record in records:
            day = record["timestamp"][:10]
            summary["first_day"] = min(summary["first_day"] or day, day)
            summary["last_day"] = max(summary["last_day"] or day, day)
        index.append({"file": f"{stem}.jsonl", "source": source_name, "conversation_uuid": thread.session, "name": "",
                      "models": sorted({r["message"]["model"] for r in records if r["type"] == "assistant"}),
                      "created_at": records[0]["timestamp"], "updated_at": records[-1]["timestamp"],
                      "messages_in_thread": len(records)})
    if index:
        try:
            create(SIDE_DIR)
            merged = merge_index(out, index)
            _write_whole(out / SIDE_DIR / "conversations.json", json.dumps(merged, ensure_ascii=False, indent=1))
            summary["indexed"] = len(merged)
        except OSError as error:
            summary["write_failed"] = summary["write_failed"] or type(error).__name__
    return summary


class CannotRead(Exception):
    """A session file this Python cannot open; its text is our own sentence and safe to print."""


def summary_lines(s, chosen=False, keep_branches=False):
    lines = [f"sessions read: {s['read']}"]
    if chosen:
        lines.append(f"sessions chosen: {s['selected']}")
    lines += [f"transcripts written: {s['written']} (sessions with nothing to import: {s['empty']}; "
              f"the same session kept twice: {s['duplicates_skipped']})",
              f"records written: {s['messages_in_thread']}; period: {s['first_day'] or '-'} to {s['last_day'] or '-'}",
              f"left out: {_tally(s['left_out'])}; set aside in {SIDE_DIR}/: {s['kept_aside']}"]
    for why, n in sorted(s["not_read"].items()):
        lines.append(f"NOT READ: {n} session(s): {why}")
    if s["failed"]:
        lines.append(f"sessions that could not be converted, skipped: {sum(s['failed'].values())} ({_tally(s['failed'])})")
    if s["write_failed"]:
        lines.append(f"the run STOPPED early ({s['write_failed']}): could not write to the output folder")
    return lines


def exit_code(summary):
    return 3 if summary["failed"] or summary["write_failed"] or summary["not_read"] else 0
