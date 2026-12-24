"""Read a ChatGPT data export and write it as Claude Code transcripts, the format SAVESELF imports.

The zip is read as it is, one conversation at a time; nothing is unpacked, nothing is sent anywhere, and only counts
are printed, never a line or a title of any conversation.

A conversation is ``{conversation_id, title, create_time, update_time, current_node, gizmo_id, mapping}``; ``mapping``
is a tree of nodes ``{parent, message}``. The thread is the branch that ends at ``current_node``; the other answers
(edits, regenerations) are counted, and ``keep_branches`` writes each as an alternate take. Words are kept exactly,
one record per message: typed text, the transcription of what was said aloud, the text next to a picture. What a
message was sent to a tool (a canvas, a memory note) is set aside in ``outside-the-thread/``. Pictures, sounds, files
and the model's reasoning stay in the export, and are counted.

An export may come from anywhere, so nothing in it is trusted.
"""
import collections
import datetime
import json
import uuid
from pathlib import Path

from .folder import (DEFAULT_CHUNK, MARKER, SIDE_DIR, NotAnExport, describe, merge_index, _check_output, _file_stem,
                     _iso, _line, _merged_index, _open_streams, _printable_type, _private_dir, _s, _stream_json_array,
                     _tally, _write_whole)

__all__ = ["write_export", "summary_lines", "exit_code", "describe", "iter_conversations"]

NAMESPACE = uuid.UUID("5a7e5e1f-0c1a-4a5e-9d3e-c4a7671077ee")
TRANSCRIPTS_DIR = "-chatgpt"
TAKES_DIR = "-chatgpt-alternate-takes"
UNKNOWN_MODEL = "chatgpt"


def iter_conversations(source, chunk=DEFAULT_CHUNK):
    """Every conversation of an export, one at a time (an object with no ``mapping`` is not one)."""
    for stream in _open_streams(source):
        for obj in _stream_json_array(stream, chunk):
            if isinstance(obj, dict) and isinstance(obj.get("mapping"), dict):
                yield obj


# ── the tree of a conversation ─────────────────────────────────────────────

def _nodes(conv):
    return {k: v for k, v in conv["mapping"].items() if isinstance(v, dict)}


def _path(nodes, leaf):
    """The node ids from the root down to ``leaf`` (a loop in the links ends the walk)."""
    path, seen, at = [], set(), leaf
    while isinstance(at, str) and at in nodes and at not in seen:
        seen.add(at)
        path.append(at)
        at = nodes[at].get("parent")
    path.reverse()
    return path


def _message(nodes, key):
    m = nodes[key].get("message")
    return m if isinstance(m, dict) else None


def _when(value):
    """A moment of the export (seconds since 1970) as a UTC datetime, or None."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        return datetime.datetime.fromtimestamp(value, datetime.timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def _leaves(nodes):
    parents = {n.get("parent") for n in nodes.values() if isinstance(n.get("parent"), str)}
    ends = [k for k in nodes if k not in parents]
    ends.sort(key=lambda k: (_s((_message(nodes, k) or {}).get("id")), k))
    ends.sort(key=lambda k: (_when((_message(nodes, k) or {}).get("create_time")) or
                             datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)))
    return ends


# ── one message ────────────────────────────────────────────────────────────

def _read(m):
    """``(kind, pieces, parts_left)``: ``kind`` is "said" for a message of the thread, else why it is not one."""
    author = m.get("author") if isinstance(m.get("author"), dict) else {}
    role = author.get("role")
    meta = m.get("metadata") if isinstance(m.get("metadata"), dict) else {}
    content = m.get("content") if isinstance(m.get("content"), dict) else {}
    kind = content.get("content_type")
    if role not in ("user", "assistant"):
        return _printable_type(role), [], []
    if meta.get("is_visually_hidden_from_conversation"):
        return "hidden", [], []
    pieces, left = [], []
    parts = content.get("parts") if isinstance(content.get("parts"), list) else []
    if kind in ("text", "multimodal_text"):
        for p in parts:
            if isinstance(p, str):
                pieces.append(p)
            elif isinstance(p, dict) and p.get("content_type") == "audio_transcription":
                pieces.append(_s(p.get("text")))
            else:
                left.append(_printable_type(p.get("content_type") if isinstance(p, dict) else None))
    elif isinstance(content.get("text"), str):
        pieces.append(content["text"])
    pieces = [p for p in pieces if p]
    if role == "assistant" and m.get("recipient") not in (None, "all"):
        return "to_a_tool", pieces, left
    if kind not in ("text", "multimodal_text"):
        return _printable_type(kind), [], left
    if not "".join(pieces).strip():
        return "empty", [], left
    return "said", pieces, left


def _records(nodes, path, session_id, start, counts):
    """The records of one branch, oldest first, and what was set aside. ``counts`` is filled."""
    records, aside, last = [], [], _when(start)
    for key in path:
        m = _message(nodes, key)
        if m is None:
            continue
        kind, pieces, left = _read(m)
        counts["non_text_parts"].update(left)
        meta = m.get("metadata") if isinstance(m.get("metadata"), dict) else {}
        files = meta.get("attachments")
        counts["files_not_imported"] += len(files) if isinstance(files, list) else 0
        origin = _s(m.get("id")) or key
        if kind != "said":
            counts["left_out"][kind] += 1
            if kind == "to_a_tool" and pieces:
                aside.append({"message_id": origin, "to": _s(m.get("recipient")), "text": "\n".join(pieces),
                              "created_at": _iso(_when(m.get("create_time"))) if _when(m.get("create_time")) else None})
            continue
        moment = _when(m.get("create_time"))
        if moment is None:
            counts["undated"] += 1
            moment = last or datetime.datetime.fromtimestamp(0, datetime.timezone.utc)
        last = moment
        role = m["author"]["role"]
        rank = f"{session_id}:{origin}:{len(records)}"
        record = {"type": role, "uuid": str(uuid.uuid5(NAMESPACE, rank)),
                  "parentUuid": records[-1]["uuid"] if records else None, "timestamp": _iso(moment),
                  "sessionId": session_id, "isSidechain": False, "cwd": "/chatgpt/chatgpt"}
        blocks = [{"type": "text", "text": p} for p in pieces]
        if role == "user":
            record["message"] = {"role": role, "content": pieces[0] if len(pieces) == 1 else blocks}
        else:
            record["message"] = {"role": role, "id": "msg_" + uuid.uuid5(NAMESPACE, "msg:" + rank).hex[:24],
                                 "model": _s(meta.get("model_slug")) or UNKNOWN_MODEL, "content": blocks}
        record["saveself"] = {"from": "chatgpt", "id": origin}
        records.append(record)
    return records, aside


def _new_counts():
    return {"left_out": collections.Counter(), "non_text_parts": collections.Counter(), "files_not_imported": 0,
            "undated": 0}


def _lines(records):
    return "".join(_line(r) + "\n" for r in records)


def _convert(conv, stem, keep_branches):
    """Everything one conversation becomes, built before anything is written."""
    nodes = _nodes(conv)
    current = conv.get("current_node")
    leaves = _leaves(nodes)
    if current not in nodes and leaves:
        current = leaves[-1]
    path = _path(nodes, current)
    counts = _new_counts()
    cid = _s(conv.get("conversation_id")) or _s(conv.get("id")) or stem
    records, aside = _records(nodes, path, cid, conv.get("create_time"), counts)

    def said(key):
        m = _message(nodes, key)
        return m is not None and _read(m)[0] == "said"

    others = {k for k in nodes if k not in set(path) and said(k)}
    takes, kept = [], set()
    if keep_branches:
        for leaf in leaves:
            branch = _path(nodes, leaf)
            new = others.intersection(branch) - kept
            if not new:
                continue
            kept |= new
            tag = uuid.uuid5(NAMESPACE, f"{cid}:{leaf}").hex[:8]
            take, _ = _records(nodes, branch, f"{cid}-alt-{tag}", conv.get("create_time"), _new_counts())
            takes.append((f"{stem}-alt-{tag}.jsonl", leaf, take))
    return records, aside, takes, counts, len(others), len(kept), cid


# ── the whole export ───────────────────────────────────────────────────────

def _new_summary():
    return {"read": 0, "selected": 0, "written": 0, "indexed": 0, "empty": 0, "failed": collections.Counter(),
            "stopped": None, "write_failed": None, "duplicates_skipped": 0, "ids_reused": 0, "messages_in_thread": 0,
            "messages_left_by_branching": 0, "left_out": collections.Counter(), "non_text_parts": collections.Counter(),
            "files_not_imported": 0, "undated": 0, "kept_aside": 0, "alternate_takes": 0,
            "kept_as_alternate_takes": 0, "takes_failed": 0, "first_day": None, "last_day": None}


def write_export(source, out, uuids=None, chunk=DEFAULT_CHUNK, keep_branches=False, gpt=None):
    """Convert an export into ``out`` (new, empty, or made by an earlier convert) and return the counts.

    A conversation that cannot be converted is counted by the name of its error and skipped. A failure of the export
    or of the disk stops the run and is named; what was written before is whole. Nothing is created before the export
    has proved to hold a conversation."""
    source, out = Path(source), Path(out)
    if not source.exists():
        raise NotAnExport("cannot read this export: no such file or folder")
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

    summary = _new_summary()
    prefixes, seen, conv_index, takes_index = tuple(uuids or ()), {}, [], []
    try:
        conversations = iter_conversations(source, chunk=chunk)
        while True:
            try:
                conv = next(conversations)
            except StopIteration:
                break
            except Exception as error:
                if summary["read"] == 0:
                    raise
                summary["stopped"] = type(error).__name__
                break
            summary["read"] += 1
            cid = _s(conv.get("conversation_id")) or _s(conv.get("id"))
            gizmo = _s(conv.get("gizmo_id")) or _s(conv.get("conversation_template_id"))
            if (prefixes and not cid.startswith(prefixes)) or \
                    (gpt and gpt not in (conv.get("gizmo_id"), conv.get("conversation_template_id"))):
                continue
            summary["selected"] += 1
            stem = _file_stem(cid, conv)
            fingerprint = (str(conv.get("update_time")), len(conv["mapping"]), _s(conv.get("current_node")))
            if stem.lower() in seen:
                if seen[stem.lower()] == fingerprint:
                    summary["duplicates_skipped"] += 1
                    continue
                n = 2
                while f"{stem}-{n}".lower() in seen:
                    n += 1
                stem = f"{stem}-{n}"
                summary["ids_reused"] += 1
            try:
                records, aside, takes, counts, left, kept, session = _convert(conv, stem, keep_branches)
                text = _lines(records)
                takes = [(name, leaf, _lines(take), len(take)) for name, leaf, take in takes]
            except Exception as error:
                summary["failed"][type(error).__name__] += 1
                continue
            seen[stem.lower()] = fingerprint
            summary["messages_left_by_branching"] += left
            summary["left_out"].update(counts["left_out"])
            summary["non_text_parts"].update(counts["non_text_parts"])
            summary["files_not_imported"] += counts["files_not_imported"]
            summary["undated"] += counts["undated"]
            if not records and not takes and not aside:
                summary["empty"] += 1
                continue
            try:
                if records:
                    _write_whole(create(TRANSCRIPTS_DIR) / f"{stem}.jsonl", text)
                    summary["written"] += 1
                    summary["messages_in_thread"] += len(records)
                    for record in records:
                        day = record["timestamp"][:10]
                        summary["first_day"] = min(summary["first_day"] or day, day)
                        summary["last_day"] = max(summary["last_day"] or day, day)
                else:
                    summary["empty"] += 1
                conv_index.append({
                    "file": f"{stem}.jsonl" if records else None, "source": "chatgpt", "conversation_uuid": session,
                    "name": _s(conv.get("title")), "gpt": gizmo or None,
                    "models": sorted({r["message"]["model"] for r in records if r["type"] == "assistant"}),
                    "created_at": records[0]["timestamp"] if records else None,
                    "updated_at": records[-1]["timestamp"] if records else None, "messages_in_thread": len(records)})
                for name, leaf, take_text, length in takes:
                    _write_whole(create(TAKES_DIR) / name, take_text)
                    summary["alternate_takes"] += 1
                    takes_index.append({"file": name, "conversation_uuid": session, "leaf_uuid": leaf,
                                        "messages": length})
                summary["kept_as_alternate_takes"] += kept
                if aside:
                    _write_whole(create(SIDE_DIR) / f"{stem}.json", json.dumps(aside, ensure_ascii=False, indent=1))
                    summary["kept_aside"] += len(aside)
            except OSError as error:
                summary["write_failed"] = type(error).__name__
                break
    except OSError as error:
        if summary["read"] == 0:
            raise
        summary["write_failed"] = type(error).__name__
    try:
        if conv_index:
            create(SIDE_DIR)
            merged = merge_index(out, conv_index)
            _write_whole(out / SIDE_DIR / "conversations.json", json.dumps(merged, ensure_ascii=False, indent=1))
            summary["indexed"] = len(merged)
        if takes_index:
            merged = _merged_index(out / SIDE_DIR / "chatgpt-alternate-takes.json", takes_index,
                                   lambda e: e.get("file"),
                                   lambda e: e.get("file") and (out / TAKES_DIR / Path(str(e["file"])).name).is_file())
            _write_whole(create(SIDE_DIR) / "chatgpt-alternate-takes.json", json.dumps(merged, ensure_ascii=False, indent=1))
    except OSError as error:
        summary["write_failed"] = summary["write_failed"] or type(error).__name__
    return summary


def summary_lines(s, chosen=False, keep_branches=False):
    """The counts of a conversion as printable lines: numbers and names of types, never a word of a chat."""
    lines = [f"conversations read: {s['read']}"]
    if chosen:
        lines.append(f"conversations chosen: {s['selected']}")
    lines += [
        f"transcripts written: {s['written']} (conversations with nothing to import: {s['empty']})",
        f"messages: {s['messages_in_thread']} in the thread, {s['messages_left_by_branching']} left out by branching "
        f"(edited or regenerated); period: {s['first_day'] or '-'} to {s['last_day'] or '-'}; "
        f"messages without a date: {s['undated']}",
        f"left out of the thread: {_tally(s['left_out'])}; sent to a tool and kept in {SIDE_DIR}/: {s['kept_aside']}",
        f"pictures, sounds and other parts that stay in your export: {_tally(s['non_text_parts'])}; "
        f"attached files not imported: {s['files_not_imported']}",
    ]
    if keep_branches:
        lines.append(f"alternate takes written: {s['alternate_takes']} (messages that live only in them: "
                     f"{s['kept_as_alternate_takes']}), in {TAKES_DIR}/")
    if s["duplicates_skipped"] or s["ids_reused"]:
        lines.append(f"the same conversation found twice and written once: {s['duplicates_skipped']}; "
                     f"an id used by two different conversations: {s['ids_reused']}")
    if s["failed"]:
        lines.append(f"conversations that could not be converted, skipped: {sum(s['failed'].values())} ({_tally(s['failed'])})")
    if s["stopped"]:
        lines.append(f"the run STOPPED early ({s['stopped']}): the export is cut or damaged; what was written before is complete")
    if s["write_failed"]:
        lines.append(f"the run STOPPED early ({s['write_failed']}): could not write to the output folder")
    return lines


def exit_code(summary):
    """0 when everything asked was converted; 3 when something was skipped or the run stopped early."""
    return 3 if summary["failed"] or summary["stopped"] or summary["write_failed"] else 0
