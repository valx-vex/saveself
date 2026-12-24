"""Read Gemini CLI session files (``~/.gemini/tmp/*/chats/session-*.json`` and ``.jsonl``) and write them as Claude
Code transcripts.

Kept: your words and the model's, its tool calls and their results, the dates and each message's id. When Gemini
CLI added file contents to what you typed, what you typed is the message and the longer version is set aside. Left
out and counted: thoughts, error and information lines, pictures, messages you rewound.
"""
import json
import uuid
from pathlib import Path

from .folder import NotAnExport, describe, _dicts, _printable_type, _s
from .sessions import Thread, exit_code, summary_lines, write_sessions

__all__ = ["write_export", "summary_lines", "exit_code", "describe"]

NAMESPACE = uuid.UUID("5a7e5e1f-0c1a-4a5e-9d3e-9e3000000001")


def _files(source):
    if source.is_file():
        return [source]
    return sorted(p for pattern in ("session-*.json", "session-*.jsonl") for p in source.rglob(pattern) if p.is_file())


def _messages(path, left):
    """``(session_id, messages)``. The newer files are a log: a message written again replaces itself, a rewind
    takes back what came from that message on."""
    if path.suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return _s(data.get("sessionId")), _dicts(data.get("messages"))
    session, messages = "", {}
    with open(path, encoding="utf-8", errors="replace") as stream:
        for n, line in enumerate(stream):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                left["unreadable_line"] += 1
                continue
            if not isinstance(row, dict):
                continue
            if "$rewindTo" in row:
                keys = list(messages)
                if row["$rewindTo"] in messages:
                    for key in keys[keys.index(row["$rewindTo"]):]:
                        del messages[key]
                        left["rewound"] += 1
            elif "$set" in row:
                replaced = row["$set"].get("messages") if isinstance(row["$set"], dict) else None
                if isinstance(replaced, list):
                    messages = {_s(m.get("id")) or f"set-{i}": m for i, m in enumerate(_dicts(replaced))}
            elif row.get("type"):
                messages[_s(row.get("id")) or f"line-{n}"] = row
            else:
                session = _s(row.get("sessionId")) or session
    return session, list(messages.values())


def _texts(content, left):
    if isinstance(content, str):
        return [content] if content.strip() else []
    texts = []
    for part in content if isinstance(content, list) else []:
        if isinstance(part, dict) and isinstance(part.get("text"), str):
            if part["text"].strip():
                texts.append(part["text"])
        else:
            left["non_text_part"] += 1
    return texts


def _result(call, left):
    """``(text, is_error)`` of a tool call, or None when the file kept no result."""
    for part in _dicts(call.get("result")):
        response = (part.get("functionResponse") or {}) if isinstance(part.get("functionResponse"), dict) else {}
        body = response.get("response") if isinstance(response.get("response"), dict) else {}
        if "error" in body:
            return _s(body["error"]) or json.dumps(body["error"], ensure_ascii=False), True
        if "output" in body:
            return _s(body["output"]) or json.dumps(body["output"], ensure_ascii=False), False
    if isinstance(call.get("result"), str):
        return call["result"], call.get("status") == "error"
    return None


def _convert(path):
    thread = Thread("gemini-cli", NAMESPACE)
    left = thread.left
    session, messages = _messages(path, left)
    thread.session = session or path.name.split(".")[0]
    used = set()
    for m in messages:
        kind, when, origin = m.get("type"), m.get("timestamp"), _s(m.get("id"))
        if kind == "user":
            texts = _texts(m.get("content"), left)
            if "displayContent" in m and m["displayContent"] != m.get("content"):
                typed = _texts(m["displayContent"], left)
                if typed:
                    thread.aside.append({"message_id": origin, "expanded": texts})
                    texts = typed
            if texts:
                thread.add("user", texts[0] if len(texts) == 1 else [{"type": "text", "text": t} for t in texts],
                           when, origin)
        elif kind == "gemini":
            blocks = [{"type": "text", "text": t} for t in _texts(m.get("content"), left)]
            left["thoughts"] += len(_dicts(m.get("thoughts")))
            results = []
            for call in _dicts(m.get("toolCalls")):
                call_id = _s(call.get("id"))
                if not call_id or call_id in used:
                    call_id = "toolu_" + uuid.uuid5(NAMESPACE, f"{thread.session}:{len(used)}").hex[:24]
                used.add(call_id)
                args = call.get("args") if isinstance(call.get("args"), dict) else {}
                blocks.append({"type": "tool_use", "id": call_id, "name": _s(call.get("name")) or "unknown_tool",
                               "input": args})
                answer = _result(call, left)
                if answer is None:
                    left["call_without_result"] += 1
                    continue
                block = {"type": "tool_result", "tool_use_id": call_id, "content": [{"type": "text", "text": answer[0]}]}
                if answer[1]:
                    block["is_error"] = True
                results.append(block)
            if blocks:
                thread.add("assistant", blocks, when, origin, _s(m.get("model")) or None)
            if results:
                thread.add("user", results, when, origin)
        else:
            left[_printable_type(kind)] += 1
    return thread


def write_export(source, out, uuids=None, keep_branches=False):
    """Convert a Gemini CLI folder (or one session file) into ``out`` and return the counts."""
    source = Path(source)
    files = _files(source) if source.exists() else []
    if not files:
        raise NotAnExport("cannot read this export: no Gemini CLI session file (session-*.json or .jsonl) there")
    return write_sessions("gemini-cli", files, _convert, out, uuids)
