"""Read an export of your claude.ai chats and write them as Claude Code transcripts, the format SAVESELF imports.

Standard library only. The export is read as a stream (one conversation at a time), so a very large export never
sits in memory. Nothing is sent anywhere, and the command prints counts, never a line of any conversation.

What an export looks like (observed on a real one, December 2026): a zip (``conversations-000.zip``) holding
``conversations.json``, a list of conversations ``{uuid, name, summary, created_at, updated_at, chat_messages[]}``.
A message is ``{uuid, parent_message_uuid, sender: human|assistant, text, created_at, attachments[], files[],
content[]}``; ``content`` is a list of typed blocks: ``text``, ``thinking``, ``tool_use``, ``tool_result``,
``token_budget``, ``injected_prompt_block``, ``document``. The site runs its tools itself, so an assistant message
holds the tool calls AND their results; a Claude Code transcript alternates them, so such a message is cut at
each result.

What is kept: the words of both sides, the thinking (with its signature, which SAVESELF does not store), the tool
calls and their results, attached files that came with their text, and the name and summary of each conversation
(``outside-the-thread/conversations.json``). What is left out of the thread, and counted: ``token_budget`` (site
plumbing) and ``injected_prompt_block`` (text the site added to a message: it goes to a side folder,
``outside-the-thread/``, and is never lost). What cannot come along, and is said: images and binary files, and the
branches of a conversation that are not the one ending at its latest message (they are counted; ``keep_branches``
writes each of them as an alternate take).

An export may come from anywhere, so nothing in it is trusted. A conversation id never becomes part of a path as it
is. A conversation that cannot be converted is counted by the name of its error and skipped, and the others go on.
Every file is written beside its place and moved in when it is complete, so a run that stops leaves whole files only.
The output folder holds private conversations: it must be new, empty, or made by an earlier convert (a later export is
converted into the same folder, so that the import skips what it already has), and it is created readable by you alone.
"""
import argparse
import collections
import datetime
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path

from .folder import (DEFAULT_CHUNK, MARKER, SIDE_DIR, NotAnExport, OutputProblem, PlainError, describe, merge_index,
                     _check_output, _clean, _dicts, _file_stem, _instant, _iso, _line, _merged_index, _open_streams,
                     _printable_type, _private_dir, _s, _stream_json_array, _t, _tally, _write_whole)

NAMESPACE = uuid.UUID("5a7e5e1f-0c1a-4a5e-9d3e-5a7e5e1f0c1a")
UNKNOWN_MODEL = "claude-ai-cloud"
UNKNOWN_TOOL = "unknown_tool"
TRANSCRIPTS_DIR = "-claude-ai"
TAKES_DIR = "-claude-ai-alternate-takes"
LEFT_OUT = ("token_budget", "injected_prompt_block")
KNOWN_BLOCKS = ("text", "thinking", "tool_use", "tool_result", "document") + LEFT_OUT
_EPOCH = datetime.datetime.fromtimestamp(0, datetime.timezone.utc)
NIL_UUID = "00000000-0000-4000-8000-000000000000"  # the parent the site gives the first message of a conversation


def _block_type(block):
    t = block.get("type")
    return t if isinstance(t, str) and t else "invalid"


def _tag(text):
    """Eight characters that name a message in a file name, whatever its id looks like."""
    plain = re.sub(r"[^A-Za-z0-9]", "", _s(text))[:8]
    return plain or hashlib.sha1(_s(text).encode("utf-8", "replace")).hexdigest()[:8]


def iter_conversations(source, chunk=DEFAULT_CHUNK):
    """Every conversation of an export, one at a time (an object whose ``chat_messages`` is not a list is not one)."""
    for stream in _open_streams(source):
        for obj in _stream_json_array(stream, chunk):
            if isinstance(obj, dict) and isinstance(obj.get("chat_messages"), list):
                yield obj


# ── dates, ids, lines ──────────────────────────────────────────────────────


def _uuid(basis, rank):
    return str(uuid.uuid5(NAMESPACE, f"{basis}:{rank}"))


def _result_text(parts, counts):
    """The content of a tool result as a list of text blocks. A part nobody knows is replaced by a short note."""
    if isinstance(parts, str):
        return [{"type": "text", "text": parts}]
    out = []
    for b in parts if isinstance(parts, list) else []:
        kind = b.get("type") if isinstance(b, dict) else None
        if kind == "text":
            out.append({"type": "text", "text": _t(b.get("text"))})
        elif kind == "knowledge":
            # a search hit: the page's title and link, then the excerpt the model was given
            head = " - ".join(x for x in (_t(b.get("title")), _t(b.get("url"))) if x)
            out.append({"type": "text", "text": (f"[{head}]\n" if head else "") + _t(b.get("text"))})
        elif kind == "rag_reference":
            out.append({"type": "text", "text": f"[reference: {_t(b.get('uri')) or _t(b.get('doc_uuid')) or '(unnamed)'}]"})
        else:
            counts["non_text_results"] += 1
            out.append({"type": "text", "text": "[non-text part of a tool result, not imported]"})
    return out or [{"type": "text", "text": ""}]


# ── choosing the branch ────────────────────────────────────────────────────

def _keys(messages):
    """One key per message: its id, or a stand-in when the export gave none."""
    keys = []
    for i, m in enumerate(messages):
        k = m.get("uuid")
        keys.append(k if isinstance(k, str) and k else f"#message-{i}")
    return keys


def _order(message, index):
    d = _instant(message.get("created_at"))
    return ((d or _EPOCH).timestamp(), index)


def _links(messages, keys):
    """``(parents, repaired)``: for each message the index of its parent in the conversation, or None for a root.

    The first message of a conversation points at the site's root marker, and so may the first messages of an edit:
    those are roots. A message whose parent link is missing, empty, points at itself or at nothing in the
    conversation follows the message that comes before it in the export (older conversations carry no links at all).
    ``repaired`` counts those."""
    index_of = {}
    for i, k in enumerate(keys):
        index_of.setdefault(k, i)
    found = []
    for i, m in enumerate(messages):
        p = m.get("parent_message_uuid")
        j = index_of.get(p) if isinstance(p, str) else None
        found.append(j if j is not None and j != i else None)
    # several messages with the root marker and not one answer to any: the marker stands for "no parent" here
    markers = sum(1 for m in messages if m.get("parent_message_uuid") == NIL_UUID)
    no_links_at_all = markers > 1 and all(j is None for j in found)
    parents, repaired = [], 0
    for i, m in enumerate(messages):
        j = found[i]
        if j is not None:
            parents.append(j)
        elif (m.get("parent_message_uuid") == NIL_UUID and not no_links_at_all) or i == 0:
            parents.append(None)
        else:
            parents.append(i - 1)
            repaired += 1
    return parents, repaired


def _walk_up(i, parents):
    """The indexes from the root down to message ``i``, oldest first (a loop in the links ends the walk)."""
    path, seen = [], set()
    while i is not None and i not in seen:
        seen.add(i)
        path.append(i)
        i = parents[i]
    path.reverse()
    return path


def _branches(messages):
    """``(thread, repaired, others, parents)``, all as indexes: the branch that ends at the most recent message that
    nobody answers (oldest first), how many parent links were repaired, the other ends (oldest first) and the links."""
    keys = _keys(messages)
    parents, repaired = _links(messages, keys)
    answered = {p for p in parents if p is not None}
    leaves = [i for i in range(len(messages)) if i not in answered] or list(range(len(messages)))
    leaves.sort(key=lambda i: _order(messages[i], i))
    thread = _walk_up(leaves[-1], parents)
    in_thread = set(thread)
    others = [i for i in leaves[:-1] if i not in in_thread]
    # messages that only point at each other have no end of their own: the latest of each such knot becomes one
    reached = set(in_thread)
    for i in others:
        reached.update(_walk_up(i, parents))
    for i in sorted(set(range(len(messages))) - reached, key=lambda i: _order(messages[i], i), reverse=True):
        if i not in reached:
            others.append(i)
            reached.update(_walk_up(i, parents))
    others.sort(key=lambda i: _order(messages[i], i))
    return thread, repaired, others, parents


# ── one thread of messages ─────────────────────────────────────────────────

def _new_counts():
    return {
        "messages_total": 0, "messages_in_thread": 0, "messages_left_by_branching": 0,
        "blocks": collections.Counter(), "left_out": {}, "unknown_types": {},
        "attachments_kept_as_text": 0, "files_not_imported": 0, "non_text_results": 0,
        "empty_thoughts": 0, "empty_messages": 0, "undated": 0, "characters": 0, "synthetic_tool_ids": 0,
        "stray_tool_results": 0, "duplicate_call_ids": 0, "kept_as_alternate_takes": 0, "no_parent_links": 0,
        "takes_failed": 0,
    }


def _records_for_thread(thread, session_id, counts, outside_thread=None, default_ts=None):
    """The Claude Code records of one branch, oldest first. ``counts`` is filled; ``outside_thread`` (a list, or None)
    receives the blocks the site injected.

    The pairing of tool calls and results is made so that the engine's replay never refuses it: every result answers
    ONE call that came before it IN THE SAME MESSAGE (the site keeps a call and its result together), every call id
    is used once, every call has a name, and a result that answers no call is kept as a note in the text, never as
    a result."""
    records = []
    last = {"t": None}
    used_ids = set()
    made_up = [0]
    default = _instant(default_ts)

    def made_up_id():
        while True:  # never an id the export already uses
            made_up[0] += 1
            candidate = "toolu_" + uuid.uuid5(NAMESPACE, f"{session_id}:tool:{made_up[0]}").hex[:24]
            if candidate not in used_ids:
                break
        counts["synthetic_tool_ids"] += 1
        return candidate

    def stamp(text, fallback):
        d = _instant(text) or _instant(fallback)
        if d is None:
            counts["undated"] += 1
            d = last["t"] or default or _EPOCH
        if last["t"] is not None and d < last["t"]:
            d = last["t"]  # a thread never goes back in time
        last["t"] = d
        return _iso(d)

    def add(kind, message, ts, origin):
        rank = len(records)
        record = {"type": kind, "uuid": _uuid(session_id, rank), "parentUuid": records[-1]["uuid"] if records else None,
                  "timestamp": ts, "sessionId": session_id, "isSidechain": False, "cwd": "/claude-ai/" + TRANSCRIPTS_DIR.strip("-")}
        if kind == "assistant":
            message = dict(message)
            message["id"] = "msg_" + uuid.uuid5(NAMESPACE, f"{session_id}:msg:{rank}").hex[:24]
            message["model"] = UNKNOWN_MODEL
        record["message"] = message
        if origin:
            record["saveself"] = {"from": "claude-ai", "id": origin}
        records.append(record)

    for m in thread:
        blocks = _dicts(m.get("content"))
        created = _s(m.get("created_at"))
        for b in blocks:
            t = _block_type(b)
            counts["blocks"][t] += 1
            if t in LEFT_OUT:
                counts["left_out"][t] = counts["left_out"].get(t, 0) + 1
            elif t not in KNOWN_BLOCKS:
                counts["unknown_types"][t] = counts["unknown_types"].get(t, 0) + 1
            if t == "injected_prompt_block" and outside_thread is not None:
                outside_thread.append({
                    "message_uuid": m.get("uuid"), "created_at": created, "sender": m.get("sender"),
                    "injection_source": b.get("injection_source"), "initial_turn_only": b.get("initial_turn_only"),
                    "prompt": b.get("prompt"),
                })

        if m.get("sender") == "human":
            text = _s(m.get("text")) or "".join(_s(b.get("text")) for b in blocks if _block_type(b) == "text")
            named = set()
            for a in _dicts(m.get("attachments")):
                name = _t(a.get("file_name")) or "(unnamed)"
                named.add(name)
                body = _s(a.get("extracted_content"))
                if body:
                    text += f"\n\n[attached file: {name}]\n{body}"
                    counts["attachments_kept_as_text"] += 1
                else:
                    text += f"\n\n[attached file: {name}] (no text was extracted)"
            for b in blocks:
                title = _t(b.get("title"))
                if _block_type(b) == "document" and title and title not in named:
                    text += f"\n\n[document: {title}]"
            for f in _dicts(m.get("files")):
                name = _t(f.get("file_name")) or "(unnamed)"
                if name in named:
                    continue  # the same file came with its text: it is not lost
                text += f"\n\n[file attached, not imported: {name}]"
                counts["files_not_imported"] += 1
            if not text.strip():
                counts["empty_messages"] += 1
                continue
            counts["characters"] += len(text)
            add("user", {"role": "user", "content": text}, stamp(created, None), _s(m.get("uuid")))
            continue

        # the assistant: its blocks, cut at every tool result
        segment, segment_ts = [], None
        waiting = []  # (assigned id, id as the export wrote it) of the calls of THIS message that wait for a result

        def flush():
            nonlocal segment, segment_ts
            if segment:
                add("assistant", {"role": "assistant", "content": segment}, stamp(segment_ts, created), _s(m.get("uuid")))
            segment, segment_ts = [], None

        for b in blocks:
            t = _block_type(b)
            block_ts = b.get("start_timestamp")
            if t == "text":
                body = _s(b.get("text"))
                if body.strip():
                    segment.append({"type": "text", "text": body})
                    counts["characters"] += len(body)
                    segment_ts = segment_ts or block_ts
            elif t == "thinking":
                body = _s(b.get("thinking"))
                if body.strip():
                    segment.append({"type": "thinking", "thinking": body, "signature": _s(b.get("signature"))})
                    segment_ts = segment_ts or block_ts
                else:
                    counts["empty_thoughts"] += 1
            elif t == "tool_use":
                wrote = _clean(_s(b.get("id")))
                call_id = wrote
                if not call_id:
                    call_id = made_up_id()  # an older export has calls with no id; the replay needs one
                elif call_id in used_ids:
                    call_id = made_up_id()
                    counts["duplicate_call_ids"] += 1
                used_ids.add(call_id)
                waiting.append((call_id, wrote))
                tool_input = b.get("input") if isinstance(b.get("input"), dict) else {}
                segment.append({"type": "tool_use", "id": call_id, "name": _s(b.get("name")) or UNKNOWN_TOOL, "input": tool_input})
                segment_ts = segment_ts or block_ts
            elif t == "tool_result":
                content = _result_text(b.get("content"), counts)
                wanted = _clean(_s(b.get("tool_use_id")))
                match = None
                if wanted:
                    match = next((w for w in waiting if w[1] == wanted or w[0] == wanted), None)
                elif waiting:
                    match = waiting[0]  # no id on the result: it answers the oldest call of this message still waiting
                if match is None:
                    # it answers no call of this message, or one that already has its result: it stays as a note
                    counts["stray_tool_results"] += 1
                    note = "".join(x["text"] for x in content)
                    segment.append({"type": "text", "text": f"[a tool result that answers no call:]\n{note}"})
                    counts["characters"] += len(note)
                    segment_ts = segment_ts or block_ts
                    continue
                waiting.remove(match)
                flush()
                block = {"type": "tool_result", "tool_use_id": match[0], "content": content}
                if b.get("is_error") is True or (isinstance(b.get("is_error"), str) and b["is_error"].strip().lower() == "true"):
                    block["is_error"] = True
                add("user", {"role": "user", "content": [block]}, stamp(block_ts, created), _s(m.get("uuid")))
            # token_budget, injected_prompt_block, document, unknown types: counted above, not part of the thread
        if not segment and not any(_block_type(b) in ("text", "thinking", "tool_use", "tool_result") for b in blocks):
            body = _s(m.get("text"))
            if body.strip():  # no usable block: fall back on the flat text field
                segment.append({"type": "text", "text": body})
                counts["characters"] += len(body)
        if segment:
            flush()
        elif not any(_block_type(b) == "tool_result" for b in blocks):
            counts["empty_messages"] += 1
    return records


# ── one conversation ───────────────────────────────────────────────────────

def convert_conversation(conv, keep_branches=False, lazy=False):
    """One conversation as ``{"records", "outside_thread", "alternate_takes", "counts"}``.

    With ``keep_branches``, every branch left behind becomes its own "alternate take": the whole path from the start
    of the conversation to the end of that branch, as a transcript of its own, named after the message it ends on
    (so its name does not change when another branch appears). The takes are a list, or, with ``lazy``, an iterator
    that builds them one at a time (the counts and ``outside_thread`` are complete once it is used up)."""
    counts = _new_counts()
    messages = _dicts(conv.get("chat_messages"))
    counts["messages_total"] = len(messages)
    result = {"records": [], "outside_thread": [], "alternate_takes": [], "counts": counts}
    if not messages:
        return result
    thread_idx, repaired, other_idx, parents = _branches(messages)
    thread = [messages[i] for i in thread_idx]
    counts["no_parent_links"] = 1 if repaired else 0
    counts["messages_in_thread"] = len(thread)
    counts["messages_left_by_branching"] = len(messages) - len(thread)
    cid = _clean(_s(conv.get("uuid")))
    default_ts = _s(conv.get("created_at"))
    result["records"] = _records_for_thread(thread, cid, counts, result["outside_thread"], default_ts)

    def takes():
        in_thread = set(thread_idx)
        kept, tags = set(), set()
        for k, leaf in enumerate(other_idx, start=1):
            path_idx = _walk_up(leaf, parents)
            tag = _tag(messages[leaf].get("uuid"))
            if tag.lower() in tags:  # a disk may not tell A from a
                tag = f"{tag}-{k}"
            tags.add(tag.lower())
            session_id = f"{cid}-alt-{tag}"
            take_outside = []
            try:
                records = _records_for_thread([messages[i] for i in path_idx], session_id, _new_counts(), take_outside, default_ts)
            except Exception:  # one take that cannot be built is counted, the next is still tried
                counts["takes_failed"] += 1
                continue
            shared = [i for i in path_idx if i in in_thread]
            kept.update(i for i in path_idx if i not in in_thread)
            # what the site added to a message that lives only in takes is kept too, once
            for item in take_outside:
                if not any(o.get("message_uuid") == item.get("message_uuid") and o.get("prompt") == item.get("prompt")
                           for o in result["outside_thread"]):
                    result["outside_thread"].append(item)
            if records:
                yield {"k": k, "tag": tag, "session_id": session_id, "leaf_uuid": messages[leaf].get("uuid"),
                       "diverges_after": messages[shared[-1]].get("uuid") if shared else None,
                       "messages": len(path_idx), "records": records}
        counts["kept_as_alternate_takes"] = len(kept)

    if keep_branches:
        result["alternate_takes"] = takes() if lazy else list(takes())
    return result


# ── writing ────────────────────────────────────────────────────────────────


def _new_summary():
    return {
        "read": 0, "selected": 0, "written": 0, "indexed": 0, "empty": 0, "failed": collections.Counter(),
        "stopped": None, "write_failed": None, "duplicates_skipped": 0, "ids_reused": 0,
        "messages_total": 0, "messages_in_thread": 0, "messages_left_by_branching": 0, "blocks": collections.Counter(),
        "left_out": collections.Counter(), "unknown_types": collections.Counter(), "attachments_kept_as_text": 0,
        "files_not_imported": 0, "non_text_results": 0, "empty_thoughts": 0, "empty_messages": 0, "undated": 0,
        "characters": 0, "turns": 0, "synthetic_tool_ids": 0, "stray_tool_results": 0, "duplicate_call_ids": 0,
        "no_parent_links": 0, "first_day": None, "last_day": None, "blocks_outside_thread": 0, "alternate_takes": 0,
        "kept_as_alternate_takes": 0, "takes_failed": 0,
    }


_SUMMED = ("messages_total", "messages_in_thread", "messages_left_by_branching", "attachments_kept_as_text",
           "files_not_imported", "non_text_results", "empty_thoughts", "empty_messages", "undated", "characters",
           "synthetic_tool_ids", "stray_tool_results", "duplicate_call_ids", "no_parent_links", "kept_as_alternate_takes")


def _add_counts(summary, c):
    for key in _SUMMED:
        summary[key] += c[key]
    for kind, n in c["blocks"].items():
        summary["blocks"][_printable_type(kind)] += n
    summary["left_out"].update(c["left_out"])
    for kind, n in c["unknown_types"].items():
        summary["unknown_types"][_printable_type(kind)] += n


def write_export(source, out, uuids=None, chunk=DEFAULT_CHUNK, keep_branches=False):
    """Convert an export into ``out`` (a folder that does not exist yet, is empty, or was made by an earlier convert);
    returns the counts. The names index and the takes index keep the entries of earlier runs whose files are still there.

    A conversation that cannot be converted is counted by the NAME of its error and skipped; the others go on. A
    failure of the export itself once some conversations were read (a cut download, a damaged zip) stops the run and
    is named in ``stopped``; a failure to write stops it too and is named in ``write_failed``. Either way what is on
    the disk is whole, and the counts and the names index are those of what was written. Nothing is created before the
    export has proved to hold a conversation. Files of an earlier run in the same folder are replaced whole, never erased."""
    source, out = Path(source), Path(out)
    if not source.exists():
        raise NotAnExport("cannot read this export: no such file or folder")
    _check_output(out)
    made = {}

    def create(*parts):
        if "out" not in made:  # the output folder itself first, private before anything sits in it
            made["out"] = _private_dir(out)
            _write_whole(out / MARKER, "Made by `hermes saveself convert`. A later export may be converted into this folder again.\n")
        key = "/".join(parts)
        if key not in made:
            made[key] = _private_dir(out.joinpath(*parts))
        return made[key]

    summary = _new_summary()
    prefixes = tuple(uuids or ())
    seen = {}  # lower-cased stem -> fingerprint of the conversation that took it (a disk may not tell A from a)
    conv_index, takes_index = [], []
    try:
        conversations = iter_conversations(source, chunk=chunk)
        while True:
            try:
                conv = next(conversations)
            except StopIteration:
                break
            except Exception as error:  # the export itself broke while it was read
                if summary["read"] == 0:
                    raise  # nothing could be read at all: this is not a usable export
                summary["stopped"] = type(error).__name__  # what was written before is whole
                break
            summary["read"] += 1
            cid = _clean(_s(conv.get("uuid")))
            if prefixes and not cid.startswith(prefixes):
                continue
            summary["selected"] += 1
            # which file name, before any work: the same conversation twice (an export and its zip) is skipped
            stem = _file_stem(cid, conv)
            messages = _dicts(conv.get("chat_messages"))
            fingerprint = (_s(conv.get("updated_at")), len(messages), _s(messages[-1].get("uuid")) if messages else "")
            reused = False
            if stem.lower() in seen:
                if seen[stem.lower()] == fingerprint:
                    summary["duplicates_skipped"] += 1
                    continue
                n = 2
                while f"{stem}-{n}".lower() in seen:
                    n += 1
                stem, reused = f"{stem}-{n}", True
            try:
                res = convert_conversation(conv, keep_branches=keep_branches, lazy=True)
                text = "".join(_line(r) + "\n" for r in res["records"])
                takes = res["alternate_takes"]
                if not res["records"]:
                    takes = list(takes)  # a thread with nothing in it: are there takes at all?
            except Exception as error:  # a malformed conversation: counted by the name of its error, never its text
                summary["failed"][type(error).__name__] += 1
                continue
            if not res["records"] and not takes:
                _add_counts(summary, res["counts"])
                summary["empty"] += 1
                continue
            try:
                seen[stem.lower()] = fingerprint
                summary["ids_reused"] += 1 if reused else 0
                name = f"{stem}.jsonl" if res["records"] else None
                entry = {"file": name, "source": "claude-ai", "conversation_uuid": cid or None, "name": _t(conv.get("name")),
                         "summary": _t(conv.get("summary")), "created_at": _s(conv.get("created_at")),
                         "updated_at": _s(conv.get("updated_at")), "messages_in_thread": res["counts"]["messages_in_thread"]}
                committed = []

                def commit():
                    """Once something of this conversation is on the disk: its name and its counts (so that they are the disk's)."""
                    if not committed:
                        committed.append(True)
                        conv_index.append(entry)
                        _add_counts(summary, res["counts"])

                if name:
                    _write_whole(create(TRANSCRIPTS_DIR) / name, text)
                    summary["written"] += 1
                    summary["turns"] += len(res["records"])
                    for edge in (res["records"][0]["timestamp"], res["records"][-1]["timestamp"]):
                        day = edge[:10]
                        summary["first_day"] = day if summary["first_day"] is None else min(summary["first_day"], day)
                        summary["last_day"] = day if summary["last_day"] is None else max(summary["last_day"], day)
                    commit()
                for take in takes:
                    try:
                        take_text = "".join(_line(r) + "\n" for r in take["records"])
                    except Exception as error:  # a take whose lines cannot be made: named by its error
                        summary["failed"][type(error).__name__] += 1
                        continue
                    take_name = f"{stem}-alt-{take['tag']}.jsonl"
                    _write_whole(create(TAKES_DIR) / take_name, take_text)
                    summary["alternate_takes"] += 1
                    takes_index.append({"file": take_name, "conversation_uuid": cid or None, "take": take["k"],
                                        "leaf_uuid": take["leaf_uuid"], "diverges_after": take["diverges_after"],
                                        "messages": take["messages"]})
                    commit()
                summary["kept_as_alternate_takes"] += res["counts"]["kept_as_alternate_takes"]
                summary["takes_failed"] += res["counts"]["takes_failed"]
                if res["outside_thread"]:
                    _write_whole(create(SIDE_DIR) / f"{stem}.json", json.dumps(res["outside_thread"], ensure_ascii=False, indent=1))
                    summary["blocks_outside_thread"] += len(res["outside_thread"])
            except OSError as error:  # the output could not be written: stop here, what is on the disk is whole
                summary["write_failed"] = type(error).__name__
                break
    except OSError as error:
        if summary["read"] == 0:
            raise  # an export that could not even be opened is not an empty one
        summary["write_failed"] = type(error).__name__
    try:
        if conv_index:
            merged = merge_index(out, conv_index)
            _write_whole(create(SIDE_DIR) / "conversations.json", json.dumps(merged, ensure_ascii=False, indent=1))
            summary["indexed"] = len(merged)
        if takes_index:
            merged = _merged_index(out / SIDE_DIR / "alternate-takes.json", takes_index, lambda e: e.get("file"),
                                   lambda e: e.get("file") and (out / TAKES_DIR / str(e["file"])).is_file())
            _write_whole(create(SIDE_DIR) / "alternate-takes.json", json.dumps(merged, ensure_ascii=False, indent=1))
    except OSError as error:
        summary["write_failed"] = summary["write_failed"] or type(error).__name__
    return summary


def summary_lines(s, chosen=False, keep_branches=False):
    """The counts of a conversion as printable lines: numbers and names of block types, never a word of a chat."""
    lines = [f"conversations read: {s['read']}"]
    if chosen:
        lines.append(f"conversations chosen: {s['selected']}")
    lines += [
        f"transcripts written: {s['written']} (conversations with nothing to import: {s['empty']})",
        f"messages: {s['messages_in_thread']} in the thread, {s['messages_left_by_branching']} left out by branching, "
        f"of {s['messages_total']}; empty messages: {s['empty_messages']}; turns written: {s['turns']}; characters: {s['characters']}",
        f"blocks seen: {_tally(s['blocks'])}",
        f"left out of the thread: {_tally(s['left_out'])}; blocks the site added, kept in {SIDE_DIR}/: {s['blocks_outside_thread']}",
        f"unknown block types: {_tally(s['unknown_types'])}",
        f"attached files kept as text: {s['attachments_kept_as_text']}; files not imported: {s['files_not_imported']}; "
        f"non-text tool results: {s['non_text_results']}; empty thoughts: {s['empty_thoughts']}",
        f"tool calls given an id: {s['synthetic_tool_ids']} (of which repeated ids: {s['duplicate_call_ids']}); "
        f"tool results that answer no call, kept as notes: {s['stray_tool_results']}",
        f"conversations whose parent links were missing, kept in the order of the export: {s['no_parent_links']}; "
        f"period: {s['first_day'] or '-'} to {s['last_day'] or '-'}; messages without a date: {s['undated']}",
    ]
    if s["indexed"]:
        lines.append(f"names and summaries of the conversations: in {SIDE_DIR}/conversations.json")
    if s["duplicates_skipped"] or s["ids_reused"]:
        lines.append(f"the same conversation found twice and written once: {s['duplicates_skipped']}; "
                     f"an id used by two different conversations: {s['ids_reused']}")
    if keep_branches:
        lines.append(f"alternate takes written: {s['alternate_takes']} (messages that live only in them: "
                     f"{s['kept_as_alternate_takes']}), in {TAKES_DIR}/")
    if s["takes_failed"]:
        lines.append(f"alternate takes that could not be built: {s['takes_failed']}")
    if s["failed"]:
        lines.append(f"conversations that could not be converted, skipped: {sum(s['failed'].values())} ({_tally(s['failed'])})")
    if s["stopped"]:
        lines.append(f"the run STOPPED early ({s['stopped']}): the export is cut or damaged; what was written before is complete")
    if s["write_failed"]:
        lines.append(f"the run STOPPED early ({s['write_failed']}): could not write to the output folder; what is on the "
                     "disk is complete, and the counts above are those of what was written")
    return lines


def exit_code(summary):
    """0 when everything asked was converted; 3 when something was skipped or the run stopped early."""
    return 3 if summary["failed"] or summary["stopped"] or summary["write_failed"] or summary["takes_failed"] else 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="convert_claude_ai",
        description="Turn a claude.ai export (a zip, a folder or conversations.json) into Claude Code transcripts that SAVESELF can import.")
    parser.add_argument("source", help="the export: conversations-000.zip, the folder that holds it, or conversations.json")
    parser.add_argument("out", help="the folder to write: new, empty, or made by an earlier convert; created readable by you alone")
    parser.add_argument("--uuid", action="append", default=[], metavar="PREFIX",
                        help="only the conversations whose id starts with PREFIX (repeat to take several)")
    parser.add_argument("--keep-branches", action="store_true",
                        help="also write each branch left behind as an alternate take of its own (off by default)")
    args = parser.parse_args(argv)
    source, out = Path(args.source).expanduser(), Path(args.out).expanduser()
    try:
        s = write_export(source, out, uuids=args.uuid, keep_branches=args.keep_branches)
    except Exception as error:  # a plain message: never a traceback, never a word of the export
        print(describe(error), file=sys.stderr)
        return 2
    if s["read"] == 0:
        print("no conversation found in this export: is it the zip claude.ai sent you, or the conversations.json inside it?",
              file=sys.stderr)
        return 2
    for line in summary_lines(s, chosen=bool(args.uuid), keep_branches=args.keep_branches):
        print(line)
    print(f"folder: {out}")
    return exit_code(s)


if __name__ == "__main__":
    sys.exit(main())
