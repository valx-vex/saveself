"""Read Codex session files (``~/.codex/sessions/**/rollout-*.jsonl``) and write them as Claude Code transcripts.

One file is one session. Read line by line, only counts are printed. Kept: your words and the model's, exactly,
its tool calls and their results, the dates and each message's id. Left out and counted: system and developer
messages, the context Codex adds by itself, reasoning (it is encrypted), pictures.
"""
import contextlib
import json
import shutil
import subprocess
import uuid
from pathlib import Path

from .folder import NotAnExport, describe, _printable_type, _s
from .sessions import CannotRead, Thread, exit_code, summary_lines, write_sessions

__all__ = ["write_export", "summary_lines", "exit_code", "describe"]

NAMESPACE = uuid.UUID("5a7e5e1f-0c1a-4a5e-9d3e-c0de00000001")
TRANSCRIPTS_DIR = "-codex"
UNKNOWN_MODEL = "codex"
# what Codex writes in your name before you have said anything
_INJECTED = ("<environment_context>", "<user_instructions>", "# AGENTS.md instructions")


NO_ZSTD = ("compressed by Codex, and this Python cannot open zstd. Run this step again with Python 3.14 or newer "
           "(uv run --python 3.14 ...), or install the zstd tool")


def _files(source):
    if source.is_file():
        return [source]
    return sorted(p for pattern in ("rollout-*.jsonl", "rollout-*.jsonl.zst") for p in source.rglob(pattern)
                  if p.is_file())


@contextlib.contextmanager
def _open_zst(path):
    """A compressed session as lines of text: Python 3.14, else the zstandard package, else the zstd tool."""
    try:
        from compression import zstd
    except ImportError:
        zstd = None
    if zstd is None:
        try:
            import zstandard as zstd
        except ImportError:
            zstd = None
    if zstd is not None:
        with zstd.open(path, "rt", encoding="utf-8", errors="replace") as stream:
            yield stream
        return
    tool = shutil.which("zstd")
    if not tool:
        raise CannotRead(NO_ZSTD)
    with subprocess.Popen([tool, "-dcq", "--", str(path)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, encoding="utf-8", errors="replace") as process:
        yield process.stdout
        process.stdout.read()
    if process.returncode:
        raise CannotRead("a compressed session is damaged: zstd could not open it")


def _lines_of(path):
    if path.name.endswith(".zst"):
        return _open_zst(path)
    return open(path, encoding="utf-8", errors="replace")


def _read_lines(path, left):
    with _lines_of(path) as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except (ValueError, RecursionError):
                left["unreadable_line"] += 1
                continue
            if isinstance(record, dict) and isinstance(record.get("payload"), dict):
                yield record


def _output_text(value, left):
    if isinstance(value, str):
        return value
    texts = []
    for b in value if isinstance(value, list) else []:
        if isinstance(b, dict) and isinstance(b.get("text"), str):
            texts.append(b["text"])
        else:
            left["non_text_part"] += 1
    return "\n".join(texts)


def _convert(path):
    """One session file as a Thread."""
    thread = Thread("codex", NAMESPACE)
    left, records, waiting, model = thread.left, thread.records, set(), UNKNOWN_MODEL

    def add(role, content, record, origin):
        thread.add(role, content, record.get("timestamp"), origin, model)

    for record in _read_lines(path, left):
        payload, kind = record["payload"], record.get("type")
        if kind == "session_meta" and not thread.session:
            thread.session = _s(payload.get("id"))
        elif kind == "turn_context":
            model = _s(payload.get("model")) or model
        elif kind == "compacted":
            left["compaction_summary"] += 1
        if kind != "response_item":
            continue
        thread.session = thread.session or path.name.split(".")[0]
        what = payload.get("type")
        origin = _s(payload.get("id")) or _s(payload.get("call_id"))
        if what == "message":
            role = payload.get("role")
            if role not in ("user", "assistant"):
                left[_printable_type(role)] += 1
                continue
            texts = []
            for b in payload.get("content") if isinstance(payload.get("content"), list) else []:
                text = b.get("text") if isinstance(b, dict) else None
                if not isinstance(text, str):
                    left["non_text_part"] += 1
                elif role == "user" and text.startswith(_INJECTED):
                    left["injected_context"] += 1
                elif text.strip():
                    texts.append(text)
            if texts:
                blocks = [{"type": "text", "text": t} for t in texts]
                add(role, texts[0] if role == "user" and len(texts) == 1 else blocks, record, origin)
        elif what in ("function_call", "custom_tool_call"):
            call = _s(payload.get("call_id")) or f"call-{len(records)}"
            if what == "custom_tool_call":
                args = {"input": _s(payload.get("input"))}
            else:
                try:
                    args = json.loads(_s(payload.get("arguments")) or "{}")
                except (ValueError, RecursionError):
                    args = None
                if not isinstance(args, dict):
                    args = {"arguments": _s(payload.get("arguments"))}
            waiting.add(call)
            add("assistant", [{"type": "tool_use", "id": call, "name": _s(payload.get("name")) or "unknown_tool",
                               "input": args}], record, origin)
        elif what in ("function_call_output", "custom_tool_call_output"):
            call = _s(payload.get("call_id"))
            if call not in waiting:
                left["stray_tool_result"] += 1
                continue
            waiting.remove(call)
            add("user", [{"type": "tool_result", "tool_use_id": call,
                          "content": [{"type": "text", "text": _output_text(payload.get("output"), left)}]}],
                record, origin)
        else:
            left[_printable_type(what)] += 1
    thread.session = thread.session or path.name.split(".")[0]
    return thread


def write_export(source, out, uuids=None, keep_branches=False):
    """Convert a sessions folder (or one session file) into ``out`` and return the counts."""
    source = Path(source)
    files = _files(source) if source.exists() else []
    if not files:
        raise NotAnExport("cannot read this export: no Codex session file (rollout-*.jsonl or .jsonl.zst) there")
    return write_sessions("codex", files, _convert, out, uuids)
