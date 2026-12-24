#!/usr/bin/env python3
"""SAVESELF importer — Claude Code transcripts to Hermes native session store.

Where this file cites "the spec" or "recon §N", it means the importer's
specification and the reconnaissance notes on the session store
(``hermes_state.py``) written before it. They are not shipped with this
file.

ABSOLUTE RULES (repeated here so a reader of just this file understands
the guardrails):

  * ``~/.claude`` (the Claude Code transcript source) is READ-ONLY, always.
    This script only ever opens transcript files for reading; it never
    creates, locks, or writes anything under ``--source``.
  * The live ``~/.hermes/state.db`` may be COPIED by an operator (a plain
    file copy, done OUTSIDE this script) but this script itself NEVER
    writes to it. v1 has NO live-import mode at all: ``--db`` is hard-
    refused whenever it resolves to the live path (see
    ``refusal_reason_for_db_path``). Refusing the real path is a feature,
    not a limitation to work around.
  * The stores of the other houses (a profile, another Hermes home) are
    covered by one rule, and by no more than it: ``--db`` is refused when
    the directory that holds it — as the path is written, and once
    symlinks are resolved — holds one of the entries a Hermes home or
    profile keeps beside its store (``HERMES_HOME_ENTRIES``: a
    ``config.yaml``, a ``SOUL.md``, a ``.env``, a ``profiles``
    directory…). Only that directory is looked at, never the ones above
    it: a store alone in a sub-directory of a house
    (``<house>/work-copy/state.db``) is accepted. That is wanted: the
    packaging of an import keeps its working copy in a directory of its
    own inside the house, on the house's filesystem, so that the finished
    store is put in place by a rename. The rule cannot tell a house from
    an ordinary folder that holds one of those entries (a project with a
    ``.env``): that folder is refused too, and the refusal names the
    entry it found. In both cases the answer is the same: import into a
    copy of ``state.db`` placed in a directory of its own.
  * Session/message CONTENT is intimate. This script's stdout, its
    ``--dry-run-report`` JSON, and every log line are metrics/verdicts/ids
    only — titles are derived from project-directory names + short session
    ids + dates (metadata, not conversation content), never from message
    text.

Mapping summary:
  * 1 transcript ``*.jsonl`` file = 1 Hermes session, for the transcripts
    that are imported: the main sessions, by default. A file kept under a
    ``subagents`` directory of the source (the sub-agents of a session,
    their workflows, the journals of those workflows) is imported only
    with ``--include-subagents``. Without the flag it is reported
    ``skipped_subagent`` from its path alone: it is not opened, the store
    is not looked up for it, and nothing about it can make the run fail.
    A file that is read and out of which no conversation row comes, no
    record of the conversation having failed — a workflow journal, whose
    records are events; a transcript made of harness records only; one
    whose conversation records hold nothing — is never a session
    (``skipped_no_conversation``). Neither leaves anything in the store,
    and neither is an error.
  * A conversation that could not be read is an error, never an absence.
    A file out of which not one conversation row could be built, and in
    which at least one conversation record (a ``user`` or ``assistant``
    record, a queued message) failed conversion, is reported
    ``status: "error"`` with the name ``NoConvertibleConversationRecord``
    and its counts by record type (``conversion_errors`` among them);
    nothing of it is stored and the run ends with exit code 1. Only a
    conversion that failed is an error: an empty transcript does not stop
    a run. A file where some conversation records convert and others fail
    is imported, its ``conversion_errors`` reported.
  * Marking: ``source="claude_code_import"``, ``archived=1`` (soft-hidden
    from default listings, still directly resumable by id/title, still
    fully searchable via FTS — confirmed by the recon), and a JSON
    breadcrumb in ``model_config``: ``{imported_from, original_session_id,
    original_path, original_size, import_run_id, import_date}``.
  * Title: ``[CC] <project-dir-short>/<session-id-8> <date-origine>``,
    disambiguated with a `` #N`` suffix on collision (the partial UNIQUE
    index on non-NULL titles + ``set_session_title``'s application-layer
    check both enforce this; we retry rather than let ValueError propagate).
  * ``system_prompt`` stays NULL (recon §2.5: functionally harmless, and
    fabricating one risks looking stale on first real resume).
  * One assistant turn = one row. Claude Code writes an answer as one
    record per content block (thinking, text, each tool_use), all sharing
    ``message.id``; those records become ONE row carrying content +
    reasoning + tool calls, placed where the first of them sat (a message
    is whole before any of its tools runs: see ``_add_record_to_turn``).
    One exception, never seen in real data: a record that brings text
    under an id after a result of one of that turn's calls was read ends
    the turn, and starts a new row at its own place — the text is not
    replayed before the result it follows.
    Records without a ``message.id`` are converted one by one. A turn never
    crosses a compaction boundary: the same id met again after a
    ``compact_boundary`` that counts (see below) starts a new row.
  * A thought is stored as text and never replayed as a signed block. The
    text of a ``thinking`` block goes to ``reasoning``; its ``signature``
    is not stored, and ``reasoning_details`` stays empty: the Anthropic
    request builder replays whatever thinking block it finds there on the
    last assistant message (signed as it is, or as a text block of the
    answer when it is not), and a signature is only valid in the
    conversation that produced it. A ``redacted_thinking`` block has no
    text: its encrypted ``data`` is not stored either, a sentence in
    ``reasoning`` says it was there. (The store's full-text search indexes
    ``content``, tool names and tool calls, not ``reasoning``.)
  * Compaction is respected. Everything is kept, only the conversation
    still in context is replayed: the conversation rows (tool-result rows
    included) whose record sits before the LAST ``compact_boundary``
    system record of the file are stored ``active = 0, compacted = 1``,
    exactly what native compaction (``archive_and_compact``) leaves behind
    — still searchable, not replayed. A boundary counts only when its
    summary follows it, before any other boundary: a marker without its
    summary — the file was read while the session compacted, the
    compaction failed — replaced nothing in the model's context, and is
    not a boundary; the last one that has its summary is used, or none.
    The summary is a ``user`` record with ``isCompactSummary: true``, or,
    without the flag (the compaction mod rebuilds the record and does not
    set it), the first ``user`` record after the boundary that speaks,
    when its text starts with the header the mod writes: a whole first
    line in square brackets that opens with ``[Compaction à découvert``
    (the text is a string, or the first text block of a list; what is
    blank before it and at the end of that line is not looked at). Three
    kinds of ``user`` record are passed over in that search, and are
    never the summary by their text: one with ``isMeta: true`` (the
    harness wrote it), one whose ``isSidechain`` is not the boundary's (a
    sub-agent's record in a main transcript), one without a word (the
    reply of a tool alone). The opening Claude Code gives a summary
    (``This session is being continued``) makes none without the flag:
    no writer is known to leave it bare on an unflagged record, and a
    person can type or paste it. The parent link is not looked at. A
    first ``user`` record that speaks and is no summary is an ordinary
    message: when no flagged summary follows it either, the boundary
    does not count, nothing is compacted, and one warning line names the
    file and the boundary. Every ``compact_boundary`` record of an
    imported file is counted, in one of two counts
    (``boundaries_counted`` and ``boundaries_not_counted`` per file,
    their ``_total`` for the run): a boundary that does not count is in
    the report whether or not it gave a warning line (nothing followed
    it, no summary was recognized, its summary said nothing). A summary
    that says nothing is no summary: the
    record must give a user row that has words (empty or blank content,
    tool results only: the marker before it stays a marker without its
    summary). A summary that is in the file and could not be converted
    does make its boundary count — the model resumed from it — and the
    replay then starts with the opener. Rows from the boundary on stay
    active, starting with the summary record — except a tool reply
    whose call sits before the boundary (the session was compacted while
    the tool ran): it is stored with the old conversation, next to its
    call, not replayed as an orphan (unless a replayed row has made a call
    of that id since: the reply is then that row's).
    ``sessions.message_count`` and ``tool_call_count`` then describe the
    active rows, as they do after a native compaction. No boundary:
    nothing changes.
  * Harness records are kept, never replayed. Every row made from a
    ``system``, ``attachment`` or ``queue-operation`` record (hook results,
    reminders, prompt snapshots holding the vendor's system prompt, model
    records, turn durations, the compaction marker itself) is stored
    ``active = 0``, wherever it sits — with ``compacted = 0`` unless
    ``HARNESS_ROWS_SEARCHABLE`` is switched on (see the constant). An
    assistant turn left with no text and no tool call (thinking only) is
    stored the same way from the last boundary on: some providers refuse
    an empty assistant message. Its reasoning stays in the table. So is a
    user row with no words (its text is blank once stripped): the
    Anthropic messages protocol refuses a text block that is empty or
    only whitespace. A tool reply may be empty and is replayed as it is.
  * Side conversations stay out of a main conversation. Old Claude Code
    versions wrote the records of a sub-agent inside the main transcript,
    each with ``isSidechain: true``. In a file that holds user/assistant
    records both with and without that flag, every row that comes from a
    flagged record (the sub-agent's task, its answers, its tool calls and
    their replies, words queued for it) is stored as a harness row: kept,
    never replayed. Replayed, they would be a user turn nobody typed and
    tool calls the model never made, standing between the ``Task`` call
    and its reply. In a file where every user/assistant record carries
    the flag (a sub-agent's own transcript) they are the conversation.
  * One attachment is the conversation, not the harness: ``queued_command``,
    the words delivered to the model in the middle of a turn (typed by the
    person while it worked, a letter from another session, the notice of a
    finished background task). The transcript holds them nowhere else.
    Its ``prompt`` becomes a user row at the record's own place and
    timestamp, converted like the content of a user record, and follows
    the compaction rule of any conversation row. Without words it stays
    the harness row it was. The active ones are counted
    (``queued_messages_replayed`` per file,
    ``queued_messages_replayed_total`` for the run).
  * The replayed conversation starts with a user message. When the first
    row that would be replayed is not a user row (the transcript starts
    with an answer; its first user record, or the summary of its last
    compaction, could not be converted), one user row holding
    ``SYNTHETIC_OPENER`` is stored just before it, with that row's
    timestamp, and counted (``synthetic_openers_added`` per file,
    ``synthetic_openers_added_total`` for the run). The Anthropic messages
    protocol refuses a conversation that starts otherwise.
  * A session is never imported with nothing to replay. When a file has
    conversation rows and not one of them would be replayed (every turn
    is a thought only, or blank; the last boundary counts and nothing
    replayed follows it), the same opener row is stored as the replay,
    alone: the last row of the session, with the date of the last
    conversation record, counted like the other. The session resumes
    there, and what came before is still stored and searchable. A file
    without a conversation row is no session at all (see above): it gets
    no opener.
  * Rows are stored in the order of the lines of the transcript, every
    one of them (the conversation that is replayed, the compacted one,
    the harness rows), because Hermes replay is row-insertion order
    (``ORDER BY id``), not stored timestamp order (recon §2.2). The dates
    of a transcript do not say the order: Claude Code writes the last
    message it kept again after the summary of a compaction, with the
    date it had; the records of ``/compact`` are dated before the
    boundary and written after its summary; a summary can be dated
    before its own boundary; and outside any compaction a record is now
    and then dated before the one written before it. Stored by date, the
    kept message went before the summary, and the replay started with an
    assistant row. An assistant turn made of several records sits at the
    line of its first record. No date is rewritten: each row keeps the
    timestamp of its record (a turn, that of its first record), and the
    session is dated by the earliest and the latest of them.
  * In the replayed conversation, tool replies follow their call. The
    rows right after an assistant row with tool calls are the replies to
    those calls, one each: a provider refuses anything else, and a
    transcript does not always say so (the body of a skill is written
    between two replies, queued words land while a tool runs, a call is in
    flight when the file is read). Each reply is stored right after its
    call; the rows that sat between them are stored after the last reply;
    a call whose result is nowhere in the transcript gets a reply row
    holding ``SYNTHETIC_TOOL_REPLY``. No timestamp is changed — replay
    reads rows in insertion order (``ORDER BY id``), and a moved row keeps
    the date of its record. Counted (``rows_moved_after_tool_replies``
    and ``synthetic_tool_replies_added`` per file, their ``_total`` for
    the run). Rows that are not replayed (harness rows, the old
    conversation) are left where they are. See
    ``_replies_follow_their_calls``.
  * ``content`` is never NULL on an imported row: a record with no text
    (tool_use only, thinking only, an empty tool_result, a system record
    without content) is stored with ``content=""``, as Hermes' own rows
    are. A NULL is replayed as ``content: None`` and a model provider
    refuses the whole request (measured 2026-11-10).
  * ``content`` is always a string on an imported row, whatever shape the
    record gave it: a list of plain text blocks is stored as its text; any
    other shape (a tool_result holding tool-reference blocks, a dict) is
    stored whole as JSON text. The store would keep a dict or a list as it
    is and replay would send it to the provider untouched.
  * A failed tool result still says it failed. The content of a
    ``tool_result`` block carrying ``is_error: true`` is stored under the
    line ``[tool error]`` (the mark, a newline, the content as it would
    be stored without it): a ``tool`` row has no column for that flag,
    and the request built from it has none. Counted, replayed or not
    (``tool_errors_marked`` per file, ``tool_errors_marked_total`` for
    the run).
  * Nothing in a content list is dropped. A list of content blocks is a
    list of objects; an element that is a string is taken as text, and
    any other element that is not an object is kept as its JSON text, in
    the order of the list.
  * Images and documents are not replayed as text. A base64 media block
    (``{"type": "image" | "document", "source": {"type": "base64", ...}}``),
    at any depth of a record that becomes rows, is stored as one sentence
    in square brackets: its media type, the length of its base64 data, and
    the uuid of the transcript record where it still is. Counted
    (``media_blocks_replaced`` per file, ``media_blocks_replaced_total``
    for the run). The transcript itself is never modified.
  * Every stored string is valid UTF-8. A transcript can hold half of a
    surrogate pair (an emoji cut in two, written as one JSON escape), and
    SQLite cannot bind it: each one is replaced by U+FFFD before its row
    is stored, and counted (``lone_surrogates_replaced`` per file,
    ``lone_surrogates_replaced_total`` for the run).
  * ``sessions.started_at``/``ended_at`` have no public "set to an
    explicit historical value" API (recon §2.1) — this script creates the
    session, appends all messages with their real timestamps, then issues
    one ``UPDATE sessions SET started_at=?, ended_at=?`` to the min/max of
    what was actually inserted. The dates of a session are those of its
    rows, never the import wall-clock time (a file without a conversation
    row is not imported, so there is always a row to date the session by).
  * Idempotence: before importing a transcript, its resolved absolute
    source path is looked up in existing breadcrumbs (NOT the filename
    stem — some real transcripts, e.g. background-workflow journals, share
    an identical basename across different directories); already-imported
    files are skipped (a re-run imports exactly zero new sessions).
  * A transcript that changed since its import is named. Claude Code
    keeps writing a session into the same file, and an imported transcript
    is never imported again: the breadcrumb records the size of the file
    at import (``original_size``, in bytes, taken before the file is
    read), and a later run gives a file whose size differs the status
    ``skipped_already_imported_changed``, counts them
    (``files_changed_since_import``) and says so in one line on stderr. A
    fresh import into a new copy of ``state.db`` brings them up to date.
    Not an error: the exit code is unchanged. A breadcrumb without a size
    (an earlier import) keeps the plain status. A sub-agent's transcript
    is named by a run with ``--include-subagents`` only: without the flag
    the store is not looked up for it.
  * A session is imported whole or not at all: the session, its rows,
    their flags, the dates and the title are ONE SQLite transaction,
    rolled back when anything fails (see ``_whole_or_not_at_all``). A
    transcript that failed leaves nothing in the store, and the next run
    imports it instead of taking it for an imported one.
  * The store's periodic maintenance (a WAL checkpoint every 50 writes, a
    merge of the search index every 1000) does not run inside that
    transaction. A run that imported at least one session does both once,
    after its last transcript (``_run_store_maintenance``).

Exit code of an import: 0 when every transcript was imported, was already
there, or was skipped by rule (a sub-agent that was not asked for, a file
without a conversation); 1 when at least one could not be imported — the
report is written first and names each of them (``status: "error"``, with
the type name of the error, never its text); 2 when the run did not
start: ``--db`` was refused, or exists and could not be opened as a
SQLite database, or the source does not exist or is not a directory (one
line on stderr, nothing imported, the target left as it was — for a
source that is not there, not even opened or created). A source that is
an existing directory with no transcript in it is a run that had nothing
to do: exit code 0.

Replay check (``--validate-replay SESSION_ID``, with ``--db``): imports
nothing and never reads ``--source``. It loads the session the way a resume
does (``get_messages_as_conversation``) and runs ``validate_replayable`` on
it, offline. Same live-path refusal as an import, and the database is
opened read-only: the validator never writes to it. Exit 0 = no violation,
3 = violations, 2 = the check could not run (refused, database file absent
or not readable as a Hermes database, a resolved path holding ``#``, ``?``
or ``%`` — the store's read-only open would read another file — or session
not found). Its output is a message count and index/role/id lines.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from hermes_constants import get_hermes_home  # noqa: E402
from hermes_state import SessionDB  # noqa: E402

try:  # Hermes 1.1 and later: sessions live behind a storage interface
    import persistence_assembly
except ImportError:
    persistence_assembly = None

logger = logging.getLogger("valxos_saveself_import")

# ── Constants ──────────────────────────────────────────────────────────

IMPORT_SOURCE = "claude_code_import"

# request_dump_*.json is the API-error debug dump pattern (recon §3, §6):
# always exclude by name, never open. Kept as an explicit, independently
# testable predicate even though its extension (.json, not .jsonl) already
# falls outside the transcript glob — defense in depth if a future run ever
# points --source somewhere broader.
DUMP_FILE_PATTERN = re.compile(r"^request_dump_.*\.json$")

# The directory in which Claude Code keeps the transcripts of the sub-agents
# of a session: ``<session>/subagents/agent-<id>.jsonl``, and deeper for a
# workflow (``<session>/subagents/workflows/wf_<id>/…``).
SUBAGENTS_DIRECTORY = "subagents"

# Conversational record types (recon §4.2): first-class user/assistant
# turns, exploded into 0..N Hermes message rows by _record_to_message_drafts.
CONVERSATIONAL_TYPES = {"user", "assistant"}

# Non-conversational but timestamped record types: preserved as annotated
# Hermes rows (zero-loss) even though they are not LLM turns.
ANNOTATION_TYPES = {"system", "attachment", "queue-operation"}

# The one attachment that is not a harness record: words that reached the
# model in the middle of a turn — typed by the person while the model
# worked, a letter from another session, the notice of a finished
# background task. They are in the transcript nowhere else, and they are
# the conversation (see _queued_message_drafts).
QUEUED_MESSAGE_ATTACHMENT_TYPE = "queued_command"

# Pure session-level bookkeeping/state records (recon §4.2): no `uuid`/
# `timestamp` of their own, so there is no date to store a row with, and
# they are no message. Not converted to rows, but every occurrence is
# counted in the per-file report so nothing vanishes silently
# ("zero-loss": rien n'est jeté; tout au plus marqué / compté).
BOOKKEEPING_TYPES = {"last-prompt", "mode", "permission-mode", "bridge-session", "file-history-snapshot"}
NON_OBJECT_RECORD_TYPE = "non-object"

# Where a stored row comes from: a user/assistant record (tool-result rows
# included), or an annotation record written by the harness around the
# conversation. Carried by every draft under "source_kind".
KIND_CONVERSATION = "conversation"
KIND_HARNESS = "harness"

# The `system` record Claude Code writes where it compacted the session.
# What sits before the LAST one that is followed by its summary had left
# the model's context (see _is_compact_summary).
COMPACT_BOUNDARY_SUBTYPE = "compact_boundary"
# How the text of a summary starts when its record carries no
# ``isCompactSummary``: the header the compaction mod writes before the
# opening Claude Code gives a summary. Nothing after « découvert »: the
# header is ``[Compaction à découvert · mod du Sénéchal · <iso> · manual]``
# in the mod's v0.1 and ``[Compaction à découvert v0.2 · <iso> · auto]`` in
# its v0.2. It is a whole line, closed by its bracket (see
# _starts_with_the_mod_header). That opening of Claude Code's (``This
# session is being continued``) is not here: see _is_compact_summary.
COMPACT_SUMMARY_HEADER_OPENING = "[Compaction à découvert"

# The user row stored just before the first replayed row when that row is
# not a user row (the transcript starts with an answer; its first user
# record, or the summary of its last compaction, could not be converted).
# A conversation has to start with a user message; this one says what it is.
# It is also the whole replay of a session none of whose rows is replayed,
# stored last (see _add_synthetic_opener).
SYNTHETIC_OPENER = (
    "[Imported from Claude Code by SAVESELF: the conversation resumes here; "
    "what came before is stored but not replayed.]"
)

# The content of the reply row stored for a tool call of the replayed
# conversation whose result is nowhere in the transcript (a call in flight
# when the file was read, a result that was never written). A provider
# refuses a call left without a reply; this one says what it is.
SYNTHETIC_TOOL_REPLY = "[SAVESELF: no result was recorded for this tool call in the Claude Code transcript.]"

# The line put on top of the stored content of a tool result whose block
# says ``is_error: true``. A ``tool`` row has no column for that flag and
# the request built from it carries none: without this line a failed call
# is replayed as an output like any other.
TOOL_ERROR_MARK = "[tool error]"

# What is kept, in ``reasoning``, of a ``redacted_thinking`` block: the
# thought has no readable text, and its encrypted data is never stored.
REDACTED_THOUGHT_NOTE = "[redacted thinking, not imported; it is still in the original Claude Code transcript]"

# Where a stored row goes (see _replay_place).
PLACE_LIVE = "live"
PLACE_COMPACTED = "compacted"
PLACE_NEVER_REPLAYED = "never_replayed"

# Harness rows (hook results, reminders, prompt snapshots, model records,
# queue operations, system notes) are kept and NEVER replayed: they are
# always stored active = 0. This switch only decides whether a default
# search finds them:
#   False -> active = 0, compacted = 0: hidden from search_messages by
#            default, like the rows of a rewind;
#   True  -> active = 0, compacted = 1: found by search, like the turns a
#            native compaction summarized away.
# This is a house decision, pending the family's word. Until it is given
# the rows stay out of search: a prompt snapshot holds the vendor's system
# prompt, and a search result is text that the session_search tool hands
# back to the model.
HARNESS_ROWS_SEARCHABLE = False

# The content blocks that carry a file as base64 text.
MEDIA_BLOCK_TYPES = ("image", "document")

# The keys of a record whose value becomes rows: ``message`` (user and
# assistant records), ``content`` (system records, queue operations) and
# ``attachment``. Not ``toolUseResult``, the harness's own copy of a tool
# result, which is not stored.
STORED_RECORD_KEYS = ("message", "content", "attachment")

# A surrogate code point (U+D800 to U+DFFF). In a Python string it is
# always a lone one: a valid pair of JSON escapes is read as the one
# character it encodes. It cannot be encoded to UTF-8, so SQLite cannot
# bind it and a provider request cannot carry it.
LONE_SURROGATE = re.compile("[\ud800-\udfff]")
REPLACEMENT_CHARACTER = "\ufffd"

# What a Hermes home or profile holds beside its state.db. A directory
# with at least one of these entries is taken for a house, and --db is
# never a store kept in such a directory (see refusal_reason_for_db_path).
HERMES_HOME_ENTRIES = (
    "config.yaml", "auth.json", "SOUL.md", ".env", ".hermes_history", "active_profile", "profiles",
)

# The characters a path must not hold to be opened read-only by the store:
# it builds a ``file:`` URI from the path without encoding it, and each of
# these means something else in a URI (see run_validate_replay).
URI_UNSAFE_PATH_CHARACTERS = ("#", "?", "%")

# Row ids per "UPDATE ... WHERE id IN (...)" statement — well under
# SQLite's bound-parameter limit (999 on older builds).
ROW_ID_CHUNK = 500


# ── Live-path hard refusal ────────────────────────────────────────────

def _hermes_home_entry_in(directory: Path) -> Optional[str]:
    """The first of ``HERMES_HOME_ENTRIES`` found in *directory*, or None.
    Reads directory entries only (a dangling symlink counts: the entry is
    there)."""
    for entry in HERMES_HOME_ENTRIES:
        if os.path.lexists(directory / entry):
            return entry
    return None


def refusal_reason_for_db_path(target: Path) -> Optional[str]:
    """Return a human-readable refusal reason if *target* is the live
    Hermes state.db, or if the directory that holds it looks like a Hermes
    home or profile, else None.

    Two live-path candidates are checked, each with two layers (a third
    rule, below them, covers the houses this process knows nothing about):

    1. The hardcoded canonical path ``~/.hermes/state.db`` under the real
       ``Path.home()`` — this is the literal ABSOLUTE-RULE path, and it is
       checked regardless of any ``HERMES_HOME`` override so a profile
       switch can never be used to sneak the real path past the guard.
    2. The currently *configured* live path, ``get_hermes_home() /
       "state.db"`` — this respects ``HERMES_HOME`` (and the multi-profile
       context-var override), so this same guard is exercised safely in
       tests: the test harness's autouse fixture redirects ``HERMES_HOME``
       to a per-test tempdir, so asserting refusal of *that* resolved path
       proves the mechanism without ever touching the real database.

    For each candidate, two independent layers of comparison run:

    a. String equality of ``Path.resolve()`` results. Cheap, and the only
       option available when *target* doesn't exist yet (e.g. a copy that
       hasn't been created), since stat-based comparison requires the file
       to be present.
    b. Filesystem-identity comparison via ``Path.samefile()`` (``(st_dev,
       st_ino)``) when both paths actually exist. This is required in
       addition to (a): ``Path.resolve()`` does NOT case-normalize on a
       case-insensitive, case-preserving filesystem (default macOS APFS),
       so a differently-cased spelling of the live path (e.g.
       ``~/.hermes/State.DB``) — or a symlink terminating at one — refers
       to the identical on-disk file yet does not string-match the
       resolved live path. Only an inode/device comparison catches that
       bypass (confirmed by an adversarial review that reproduced it).

    3. The directory that holds the target: the target is refused when
       that directory looks like a Hermes home or a Hermes profile, i.e.
       holds at least one of ``HERMES_HOME_ENTRIES``. The two candidates
       above are the homes this process can name; a profile store
       (``<home>/profiles/<name>/state.db``) or the store of another
       Hermes home on the machine is neither. Both the directory as the
       path is written and the directory once symlinks are resolved are
       looked at: a symlink kept in an empty directory and pointing at a
       house's store is refused, and so is a house's ``state.db`` that is
       itself a symlink to a file kept elsewhere.

       That directory and no other. The directories above it are not
       looked at: a store alone in a sub-directory of a house
       (``<house>/work-copy/state.db``) is accepted, whatever the house
       holds. That is wanted, not an oversight: the packaging of an import
       keeps its working copy in a directory of its own inside the house,
       on the same filesystem, so that the finished store is put in place
       by a rename. It also means the rule does not keep every write out
       of a house's tree: it keeps the importer out of a house's store.

       What the rule takes for a house is a directory that holds one of
       those entries, whatever it really is: an ordinary project folder
       with a ``.env`` or a ``profiles`` directory is refused too. The
       refusal names the entry that was found, and the answer is the same
       for both: a copy of ``state.db`` placed in a directory of its own.

       What the rule does not see: a house directory that holds none of
       the entries, and a hard link to the store of a house this process
       cannot name (a second name for the same inode says nothing of the
       directory of the first).

    This function does no filesystem writes and never opens a database
    connection — resolving paths and stat-ing them are both read-only, so
    it is safe to call with the real live path in a test.
    """
    resolved = target.expanduser().resolve()

    candidates = (
        ("the canonical live Hermes state.db", Path.home() / ".hermes" / "state.db"),
        ("the currently configured live Hermes state.db", get_hermes_home() / "state.db"),
    )

    for label, live_path in candidates:
        live_resolved = live_path.resolve()

        if resolved == live_resolved:
            return (
                f"{target} resolves to {label} ({live_resolved}). This "
                "importer has no live-import mode in v1 — point --db at a "
                "COPY instead."
            )

        try:
            if resolved.samefile(live_path):
                return (
                    f"{target} is the same file on disk as {label} "
                    f"({live_resolved}) — same inode, different spelling "
                    "(case and/or a symlink). This importer has no "
                    "live-import mode in v1 — point --db at a COPY instead."
                )
        except OSError:
            # Either path doesn't exist (or isn't stat-able) — nothing more
            # to compare via filesystem identity; the string check above is
            # the only signal available in that case.
            pass

    # 3. Any house this process cannot name. The directory the target
    #    sits in — as it is written, and once symlinks are resolved — must
    #    not look like a Hermes home or profile. That directory only: the
    #    ones above it are not looked at (see the docstring for why).
    for directory in dict.fromkeys((Path(os.path.abspath(target.expanduser())).parent, resolved.parent)):
        entry = _hermes_home_entry_in(directory)
        if entry is not None:
            return (
                f"{target} sits in {directory}, which contains `{entry}`: a directory "
                "that holds that entry is taken for a Hermes home or profile, even when "
                "it is an ordinary folder. Import into a copy of state.db placed in a "
                "directory of its own."
            )

    return None


# ── File discovery ────────────────────────────────────────────────────

def is_transcript_file(path: Path) -> bool:
    """True if *path* is an importable Claude Code transcript file.

    Requires a real file (not a directory) with a ``.jsonl`` suffix, and
    defensively excludes anything matching the ``request_dump_*.json``
    debug-dump pattern (see ``DUMP_FILE_PATTERN``).
    """
    if not path.is_file():
        return False
    if DUMP_FILE_PATTERN.match(path.name):
        return False
    return path.suffix == ".jsonl"


def discover_transcripts(source_dir: Path, limit: Optional[int] = None) -> List[Path]:
    """Recursively find transcript files under *source_dir* (read-only).

    Every returned path is canonicalized via ``.resolve()`` — this is what
    makes the breadcrumb's ``original_path`` (and therefore the idempotence
    lookup keyed on it) stable regardless of whether ``--source`` was
    passed as an absolute or a relative path: without this, importing the
    same directory once via an absolute ``--source`` and once via a
    relative one produced two different ``original_path`` strings for the
    identical file, so the second run's idempotence lookup missed and
    double-imported it (reproduced by an adversarial review). Resolving
    each child path individually (rather than only the *source_dir* root)
    also defends against symlinked components deeper in the tree.

    Sorted by full path string for a deterministic, reproducible order —
    this is what makes ``--limit N`` ("first N transcript files") mean the
    same thing across repeated staged dry-runs.
    """
    if not source_dir.exists():
        return []
    resolved_root = source_dir.resolve()
    candidates = sorted(
        (p.resolve() for p in resolved_root.rglob("*") if is_transcript_file(p)),
        key=lambda p: str(p),
    )
    if limit is not None:
        candidates = candidates[:limit]
    return candidates


def is_subagent_transcript(path: Path, source_dir: Path) -> bool:
    """True when *path* is the transcript of a sub-agent: one of the
    directories between *source_dir* and the file is named ``subagents``.

    The segment is looked for in the path relative to the source, never
    above it: a source that itself sits under a folder of that name still
    holds main transcripts. Both paths are expected resolved, as
    ``discover_transcripts`` and ``main`` give them.
    """
    return SUBAGENTS_DIRECTORY in Path(os.path.relpath(path, source_dir)).parts


# ── Timestamp parsing ─────────────────────────────────────────────────

def _iso_to_epoch(ts_str: str) -> float:
    """Parse a Claude Code transcript ISO-8601 timestamp to a Unix epoch float."""
    s = ts_str[:-1] + "+00:00" if ts_str.endswith("Z") else ts_str
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


# ── Record -> Hermes message draft mapping ────────────────────────────

def _content_blocks(content: Any) -> Optional[List[Any]]:
    """Return a record's ``message.content`` as a list of content blocks, or
    None when its shape is not one this importer knows.

    No content gives no block; a plain string is one text block except
    when the string is empty; a list is the block list itself. Consequently,
    an empty string gives no row, while a whitespace-only string gives one
    blank row: it is kept for fidelity but stored inactive because it has
    nothing a provider can replay.
    """
    if content is None:
        return []
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    if isinstance(content, list):
        return content
    return None


def _new_turn_parts() -> Dict[str, List[Any]]:
    """Empty accumulator for what makes one primary row."""
    return {"text": [], "thinking": [], "tool_uses": []}


def _sort_blocks_into(parts: Dict[str, List[Any]], blocks: List[Any], ts: float) -> List[Dict[str, Any]]:
    """File *blocks* (the content of one record) into *parts*, in order, and
    return the ``role="tool"`` drafts for the ``tool_result`` blocks met —
    those are rows of their own, never part of a primary row."""
    tool_result_drafts: List[Dict[str, Any]] = []
    for block in blocks:
        if not isinstance(block, dict):
            # Not a block. Nothing of a content list is dropped: a string
            # is text, anything else is kept as its JSON text.
            parts["text"].append(block if isinstance(block, str) else json.dumps(block, ensure_ascii=False))
            continue
        btype = block.get("type")
        if btype == "text":
            parts["text"].append(block.get("text") or "")
        elif btype == "thinking":
            # The text of the thought, and nothing else of its block: a
            # signature is valid in the conversation that produced it, and
            # an imported session is another one (see _primary_draft).
            parts["thinking"].append(block.get("thinking") or "")
        elif btype == "redacted_thinking":
            # A thought the vendor returned encrypted: no text to keep,
            # and its data is as bound to its conversation as a signature.
            # A sentence says it was there.
            parts["thinking"].append(REDACTED_THOUGHT_NOTE)
        elif btype == "tool_use":
            parts["tool_uses"].append(block)
        elif btype == "tool_result":
            draft = {
                "role": "tool",
                "content": block.get("content"),
                "tool_call_id": block.get("tool_use_id"),
                "timestamp": ts,
            }
            if block.get("is_error") is True:
                # A failed call still says it failed: the mark, a newline,
                # then the content as it is stored. ``tool_error`` is not a
                # column; it is there so the marked rows can be counted.
                draft["content"] = f"{TOOL_ERROR_MARK}\n{_replayable_content(draft['content'])}"
                draft["tool_error"] = True
            tool_result_drafts.append(draft)
        else:
            # Unrecognized block type: zero-loss means we never silently
            # drop it — fold a JSON-tagged marker into the primary row's
            # text instead of inventing a new native mapping for it.
            parts["text"].append(json.dumps({"_unrecognized_block": block}))
    return tool_result_drafts


def _primary_draft(role: Any, ts: float, parts: Dict[str, List[Any]]) -> Optional[Dict[str, Any]]:
    """Build the one primary row carrying *parts* (text + reasoning + tool
    calls together), or None when there is nothing to carry."""
    text_parts = parts["text"]
    thinking_parts = parts["thinking"]
    tool_use_blocks = parts["tool_uses"]
    if not (text_parts or thinking_parts or tool_use_blocks):
        return None

    primary: Dict[str, Any] = {"role": role, "timestamp": ts}
    if text_parts:
        primary["content"] = "\n\n".join(p for p in text_parts if p)
    if thinking_parts:
        # A thought is stored as text, in ``reasoning``, and never as a
        # block in ``reasoning_details``. The Anthropic request builder
        # replays the thinking blocks it finds there on the last assistant
        # message: a signed one goes out with its signature, an unsigned
        # one goes out as a text block of the answer (or, on an endpoint
        # that keeps unsigned thinking, as a thinking block). Dropping the
        # signature is therefore not enough; with no ``reasoning_details``
        # the builder sends nothing of the thought (measured 2026-11-10
        # with ``build_anthropic_kwargs``, offline).
        primary["reasoning"] = "\n\n".join(p for p in thinking_parts if p)
    if tool_use_blocks:
        # Native Hermes shape (what its own rows carry and what replay
        # sends back to a provider): the input travels as a JSON string
        # under function.arguments, never as a bare object. A tool_use
        # with no input carries an empty object, never the string "null".
        primary["tool_calls"] = [
            {
                "id": b.get("id"),
                "type": "function",
                "function": {
                    "name": b.get("name"),
                    "arguments": json.dumps(
                        {} if b.get("input") is None else b.get("input"), ensure_ascii=False
                    ),
                },
            }
            for b in tool_use_blocks
        ]
        names = [b.get("name") for b in tool_use_blocks if b.get("name")]
        if names:
            primary["tool_name"] = names[0] if len(names) == 1 else ",".join(names)
    return primary


def _message_of(record: Dict[str, Any]) -> Dict[str, Any]:
    """The ``message`` object of a ``user`` or ``assistant`` record.

    A record without one — no key, or ``null`` — has an empty message: it
    is an empty record, and nothing failed. A ``message`` that is present
    and is not an object cannot be converted, whatever its value: ``0``,
    ``""``, ``[]`` and ``false`` are no more an object than ``42`` is, and
    the rule does not depend on truthiness. Raises ``TypeError`` for it,
    with a text of its own (never the value).
    """
    message = record.get("message")
    if message is None:
        return {}
    if not isinstance(message, dict):
        raise TypeError("the message of a record is not an object")
    return message


def _record_to_message_drafts(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Convert one 'user' or 'assistant' JSONL record into 0..N Hermes
    ``append_message``-ready draft dicts (session_id omitted; caller adds it),
    in the order they should be inserted.

    One JSONL record maps to at most one "primary" row (matching Hermes'
    own native convention of a single row per turn carrying content +
    reasoning + tool_calls together — see hermes_cli/cli_commands_mixin.py's
    branch-copy path), plus one additional ``role="tool"`` row per
    ``tool_result`` block found (matching the native convention used
    elsewhere in this codebase for tool replies, e.g.
    agent/conversation_loop.py). tool_result rows are emitted before the
    primary row since they most often resolve a tool_use from an earlier
    turn; when a record is pure tool_result(s) with no text/thinking/
    tool_use, there is no primary row at all (nothing textual to attach to
    a user/assistant-role row) — matching the recon's observation that
    such user records exist purely to carry a tool's reply.

    An assistant answer written as several records is not converted here:
    see ``_assistant_turn_id`` and ``_add_record_to_turn``.
    """
    message = _message_of(record)
    role = message.get("role") or record.get("type")
    ts = _iso_to_epoch(record["timestamp"])
    content = message.get("content")

    blocks = _content_blocks(content)
    if blocks is None:
        # Unknown shape — preserve losslessly rather than dropping it.
        return [{"role": role, "content": content, "timestamp": ts}]

    parts = _new_turn_parts()
    drafts = _sort_blocks_into(parts, blocks, ts)
    primary = _primary_draft(role, ts, parts)
    if primary is not None:
        drafts.append(primary)
    return drafts


def _is_sidechain(record: Dict[str, Any]) -> bool:
    """True for a record of a side conversation (``isSidechain: true``):
    one a sub-agent wrote or was given, not the main conversation."""
    return record.get("isSidechain") is True


def _assistant_turn_id(record: Dict[str, Any]) -> Optional[str]:
    """Return the ``message.id`` under which an assistant record joins the
    other records of the same answer, or None when it is converted alone.

    Claude Code writes one assistant answer as one record per content block
    (thinking, text, each tool_use), all carrying the same ``message.id``.
    A record without a usable id, or whose content has an unknown shape,
    stays on the one-record path (``_record_to_message_drafts``).
    """
    if record.get("type") != "assistant":
        return None
    message = _message_of(record)
    turn_id = message.get("id")
    if not isinstance(turn_id, str) or not turn_id:
        return None
    if _content_blocks(message.get("content")) is None:
        return None
    return turn_id


def _add_record_to_turn(
    turns: Dict[Any, Dict[str, Any]],
    turn_key: Any,
    record: Dict[str, Any],
    line_no: int,
    *,
    waiting_turns: Dict[Any, Dict[str, Any]],
    closed_turns: List[Dict[str, Any]],
    answered_call_ids: set,
) -> List[Dict[str, Any]]:
    """Add one assistant record to the turn *turn_key* in *turns* (created
    at this record's source line, with its timestamp, if it is the first
    of its key), and return the tool_result drafts the record carried, if
    any. The key is the record's ``message.id`` and whether it is a
    sidechain record: a sub-agent's record never joins an answer of the
    main conversation.

    The turn becomes ONE primary row once the whole file is read
    (``_primary_draft``): the way Hermes stores a turn, and the way a
    provider wants it back. The timestamp is parsed before anything is
    touched, so a record that cannot be converted leaves its turn intact.

    Why the row sits where the FIRST record of the turn sat (at its line:
    the dates place no row), when records of the same id may come after a
    tool result. A model produces every block of one assistant message
    before any tool runs: when the message ends, no result exists yet.
    The records of one ``message.id`` that Claude Code writes after a
    tool result are therefore not something the model said after seeing
    that result. They are further tool calls of the same message, written
    as each tool is started. The whole message was said at its first
    record; its replies come after it.
    Measured on a real 35-day transcript: 1,155 turns have a tool result
    between their first and their last record, and the assistant blocks
    written after it are 1,784 ``tool_use`` blocks and not one text
    block.

    Text is the exception, should it ever come. A record that brings text
    while a result of one of the turn's calls has already been read
    (*answered_call_ids*: the ids the tool results read so far name) is
    something said after that result. Put in the first row it would be
    replayed before the result, and before what the person said in
    between. So the turn ends there: it is moved to *closed_turns*, from
    *turns* and from *waiting_turns* (the turns that wait behind a
    ``compact_boundary`` not yet known to count, where the turn may still
    be), and the record starts a new turn of that key at its own place.
    Later records of the id join the new turn. Calls and thoughts written
    after a result do not end a turn.
    """
    message = _message_of(record)
    ts = _iso_to_epoch(record["timestamp"])
    parts = _new_turn_parts()
    tool_result_drafts = _sort_blocks_into(parts, _content_blocks(message.get("content")) or [], ts)
    if any(parts["text"]):
        open_turns = [held for held in (waiting_turns, turns) if turn_key in held]
        if any(
            _usable_id(call.get("id")) in answered_call_ids
            for held in open_turns
            for call in held[turn_key]["parts"]["tool_uses"]
        ):
            for held in open_turns:
                closed_turns.append(held.pop(turn_key))
    turn = turns.get(turn_key)
    if turn is None:
        turn = {
            "role": message.get("role") or record.get("type"),
            "timestamp": ts,
            "line_no": line_no,
            "sidechain": _is_sidechain(record),
            "parts": _new_turn_parts(),
        }
        turns[turn_key] = turn
    for kind, values in parts.items():
        turn["parts"][kind].extend(values)
    return tool_result_drafts


def _annotation_record_to_draft(record: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Convert a non-conversational-but-timestamped record (system/
    attachment/queue-operation) into a single annotated Hermes message
    draft, or None if it lacks a timestamp (defensive; recon shows all
    three of these types do carry one)."""
    rtype = record.get("type")
    ts_raw = record.get("timestamp")
    if not ts_raw:
        return None
    ts = _iso_to_epoch(ts_raw)

    if rtype == "system":
        return {"role": "system", "content": record.get("content"), "timestamp": ts}

    if rtype == "attachment":
        att = record.get("attachment") or {}
        text_content = att.get("content")
        if text_content is None:
            # Hook records may carry stdout/stderr instead of a unified
            # `content` field — preserve everything losslessly.
            text_content = "\n".join(
                filter(None, [att.get("stdout"), att.get("stderr")])
            ) or json.dumps(att)
        return {
            "role": "tool",
            "content": text_content,
            "tool_name": att.get("hookName"),
            "tool_call_id": att.get("toolUseID"),
            "timestamp": ts,
        }

    if rtype == "queue-operation":
        return {
            "role": "system",
            "content": json.dumps({"operation": record.get("operation"), "content": record.get("content")}),
            "timestamp": ts,
        }

    return None


def _has_words(content: Any) -> bool:
    """False for no content and for blank text; True for anything else (a
    shape that is not text is kept, whatever it holds)."""
    if content is None:
        return False
    return bool(content.strip()) if isinstance(content, str) else True


def _is_queued_message(record: Dict[str, Any]) -> bool:
    """True for the ``attachment`` record that delivered queued words in
    the middle of a turn (``attachment.type == "queued_command"``): a
    record of the conversation, whether or not a row comes out of it."""
    attachment = record.get("attachment")
    return (
        record.get("type") == "attachment"
        and isinstance(attachment, dict)
        and attachment.get("type") == QUEUED_MESSAGE_ATTACHMENT_TYPE
    )


def _queued_message_drafts(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The conversation drafts of an ``attachment`` record that delivered
    queued words in the middle of a turn (``attachment.type ==
    "queued_command"``), or an empty list when *record* is not one, says
    nothing, or has no timestamp to date its rows — it is then converted as
    the harness record it otherwise is (``_annotation_record_to_draft``).

    ``attachment.prompt`` is what was said: a string, or a list of content
    blocks. It goes through the conversion of a user record's content
    (``_record_to_message_drafts``), at the record's own timestamp. Each
    draft carries ``queued_message`` (not a column) so the rows can be
    counted.
    """
    if not _is_queued_message(record) or not record.get("timestamp"):
        return []
    drafts = _record_to_message_drafts(
        {
            "type": "user",
            "timestamp": record["timestamp"],
            "message": {"role": "user", "content": record["attachment"].get("prompt")},
        }
    )
    drafts = [draft for draft in drafts if draft.get("role") != "user" or _has_words(draft.get("content"))]
    for draft in drafts:
        draft["queued_message"] = True
    return drafts


# ── Media blocks ───────────────────────────────────────────────────────

def _is_base64_media_block(value: Any) -> bool:
    """True for a content block that carries a file as base64 text:
    ``{"type": "image" | "document", "source": {"type": "base64",
    "media_type": ..., "data": <str>}}``. An image given by its URL, a
    document given as plain text are not such blocks."""
    if not isinstance(value, dict) or value.get("type") not in MEDIA_BLOCK_TYPES:
        return False
    source = value.get("source")
    return isinstance(source, dict) and source.get("type") == "base64" and isinstance(source.get("data"), str)


def _media_pointer_block(block: Dict[str, Any], record_uuid: Optional[str]) -> Dict[str, str]:
    """The plain text block stored in place of the base64 media *block*:
    one sentence that says what was there and where it still is."""
    source = block["source"]
    media_type = source.get("media_type")
    what = f"{media_type} {block['type']}" if isinstance(media_type, str) and media_type else block["type"]
    where = "it is still in the original Claude Code transcript"
    if record_uuid:
        where += f", record {record_uuid}"
    return {
        "type": "text",
        "text": f"[{what}, {len(source['data'])} base64 characters, not imported; {where}]",
    }


def _replace_media_blocks(
    container: Any, record_uuid: Optional[str], only: Optional[Tuple[str, ...]] = None
) -> int:
    """Replace every base64 media block found in *container* — a list or a
    dict parsed from one transcript line, walked to any depth — by its
    pointer block, and return how many were replaced. With *only*, just
    those keys of *container* are looked at (the depth below them is not
    limited).

    A base64 image stored as JSON text would be replayed to a model as
    megabytes of characters. The change is made in the parsed copy of the
    line: the transcript file itself is only ever read.
    """
    if isinstance(container, list):
        items = list(enumerate(container))
    elif isinstance(container, dict):
        items = [(key, value) for key, value in container.items() if only is None or key in only]
    else:
        return 0
    replaced = 0
    for key, value in items:
        if _is_base64_media_block(value):
            container[key] = _media_pointer_block(value, record_uuid)
            replaced += 1
        else:
            replaced += _replace_media_blocks(value, record_uuid)
    return replaced


# ── Compaction boundaries ──────────────────────────────────────────────

def _texts_of_user_record(record: Dict[str, Any]) -> List[str]:
    """The texts a ``user`` record holds, in order: its ``message.content``
    when that is a string, the text of each of its text blocks when it is
    a list. Nothing else is text here: a tool result, an image, a content
    of another shape give none."""
    message = record.get("message")
    if not isinstance(message, dict):
        return []
    content = message.get("content")
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [
            block["text"]
            for block in content
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
        ]
    return []


def _speaks_after_boundary(record: Dict[str, Any], *, boundary_is_sidechain: bool) -> bool:
    """True for a ``user`` record that can hold the place of the first one
    that speaks after a ``compact_boundary``: the only place where a
    record without ``isCompactSummary`` can be the summary (see
    ``_is_compact_summary``). Passed over, whatever their text:

      * a record with ``isMeta: true``: the harness wrote it in the
        person's place (what a hook fed back, the caveat of a local
        command);
      * a record whose ``isSidechain`` is not that of the boundary record
        (*boundary_is_sidechain*): a sub-agent's record in a main
        transcript is not of the conversation that was compacted. In a
        sub-agent's own transcript the boundary carries the flag too, and
        its records are not passed over;
      * a record without a word, none of its texts having any
        (``_has_words``): the reply of a tool alone, blank text.

    Written between a boundary and its summary, any of them used to take
    that place: the summary the mod rebuilt was then an ordinary message,
    and the whole conversation was replayed. They are passed over for
    this only: each is stored, and replayed or not, as it is anywhere.
    """
    if record.get("isMeta") is True:
        return False
    if _is_sidechain(record) != boundary_is_sidechain:
        return False
    return any(_has_words(text) for text in _texts_of_user_record(record))


def _starts_with_the_mod_header(text: str) -> bool:
    """True when *text* starts with the header the compaction mod writes
    before a summary: its first line, what is blank before it and at its
    end put aside, opens with ``COMPACT_SUMMARY_HEADER_OPENING`` and ends
    with ``]``. A line that goes on after the bracket is a person quoting
    the header before their own words."""
    first_line = text.lstrip().split("\n", 1)[0].rstrip()
    return first_line.startswith(COMPACT_SUMMARY_HEADER_OPENING) and first_line.endswith("]")


def _is_compact_summary(record: Dict[str, Any], *, first_to_speak_after_boundary: bool) -> bool:
    """True for the record written after a ``compact_boundary`` to carry
    the summary the model resumed with. It is a ``user`` record, and:

      * it carries ``isCompactSummary: true``: the record Claude Code
        writes, wherever it sits between its boundary and the next; or
      * it carries no flag, it is the first ``user`` record after the
        boundary that speaks (*first_to_speak_after_boundary*, see
        ``_speaks_after_boundary``), and its text starts with the header
        of the compaction mod (``_starts_with_the_mod_header``): the
        record the mod rebuilds. The text is ``message.content`` when it
        is a string, the first text block when it is a list. A later
        record that starts the same way is a person quoting those words.

    Without the flag, that header is the only sign. The opening Claude
    Code gives a summary (``This session is being continued``) is not
    one: Claude Code flags the record it writes and the mod puts its
    header before that opening, so no writer is known to leave it bare on
    an unflagged record, while a person can type or paste it as the first
    message after a compaction that failed. Taken for a summary, that
    message would have the whole conversation stored as compacted without
    a word. A summary that is missed is not silent: its boundary is
    counted in the report (``boundaries_not_counted``) and named in a
    warning line.

    The parent link is not looked at: the summaries Claude Code writes do
    not always point at their boundary.

    A boundary counts only when this record follows it, before any other
    boundary, and says something (``_summary_makes_its_boundary_count``).
    A marker without its summary (the file was read while the session
    compacted, the compaction failed) replaced nothing in the model's
    context: taken for a boundary, it would store the whole conversation
    as compacted and leave nothing to replay.
    """
    if record.get("type") != "user":
        return False
    if record.get("isCompactSummary") is True:
        return True
    if not first_to_speak_after_boundary:
        return False
    texts = _texts_of_user_record(record)
    return bool(texts) and _starts_with_the_mod_header(texts[0])


def _summary_makes_its_boundary_count(drafts: Optional[List[Dict[str, Any]]]) -> bool:
    """Whether the boundary before a summary record counts, given what
    the conversion of that record gave: its *drafts*, or None when it
    raised.

      * It gave a user row that has words: the summary is what the model
        resumed from, and the replay starts with it.
      * It gave no such row — empty or blank content, tool results only:
        a summary that says nothing replaced nothing. Counted, its
        boundary would store the whole conversation as compacted and
        leave no row to replay (or a tool reply without its call).
      * It could not be converted (None): the summary is in the file and
        had something in it, the model did resume from it. The boundary
        counts, the row is missing, and the replay starts with the opener.
    """
    if drafts is None:
        return True
    return any(draft.get("role") == "user" and _has_words(draft.get("content")) for draft in drafts)


def _turns_rejoined(
    before: Dict[Any, Dict[str, Any]], after: Dict[Any, Dict[str, Any]]
) -> Dict[Any, Dict[str, Any]]:
    """The assistant turns assembled *before* and *after* a marker that
    turned out not to be a boundary, as the one set they would be had the
    marker not been there: a turn of *after* whose id is in *before* gives
    its parts to that turn, in order (it keeps the place of its first
    record); any other turn of *after* is added as it is."""
    for turn_id, turn in after.items():
        earlier = before.get(turn_id)
        if earlier is None:
            before[turn_id] = turn
            continue
        for kind, values in turn["parts"].items():
            earlier["parts"][kind].extend(values)
    return before


def _warn_of_boundary_without_summary(
    path: Path, boundary_line: int, ordinary_first_user_line: Optional[int]
) -> None:
    """One warning line for a marker that turned out not to be a boundary
    although a ``user`` record that speaks followed it (see
    ``_speaks_after_boundary``): that record was not recognized as its
    summary (*ordinary_first_user_line*: a person's message, or a summary
    written in a way this importer does not know) and no flagged summary
    came after it. Nothing before the marker is compacted. The path of
    the transcript and line numbers only, never content. A marker no such
    record followed, or whose summary said nothing, gives no line: it is
    in the report all the same (``boundaries_not_counted``)."""
    if ordinary_first_user_line is None:
        return
    logger.warning(
        "frontière sans résumé reconnu in %s: compact_boundary line %d, "
        "first user record line %d kept as ordinary",
        path,
        boundary_line,
        ordinary_first_user_line,
    )


# ── Per-file parsing ───────────────────────────────────────────────────

def parse_transcript_file(path: Path) -> Dict[str, Any]:
    """Read and parse one Claude Code transcript file (read-only; the file
    is opened for reading only, never written/locked/moved).

    Returns a dict with:
      - message_drafts: list of append_message-ready dicts, in the order
        of the lines of the file (never by date: see the module
        docstring), the rows of one record in the order they were made.
        Each also carries two keys that are not columns: ``source_line``
        (the file line of the record it comes from — for an assistant
        turn, of its first record) and ``source_kind``
        (``KIND_CONVERSATION`` or ``KIND_HARNESS``).
      - last_compact_boundary_line: the file line of the LAST ``system``
        record with ``subtype == "compact_boundary"`` whose summary follows
        it and makes it count (see ``_is_compact_summary`` and
        ``_summary_makes_its_boundary_count``), or None.
      - boundaries_counted, boundaries_not_counted: how many of the
        file's ``compact_boundary`` records count that way, and how many
        do not (nothing follows the marker, no summary is recognized
        after it, its summary says nothing). Every such record is in one
        of the two.
      - original_session_id: the transcript's own uuid (filename stem)
      - record_type_counts: {type: count} across every JSONL line seen;
        valid JSON values that are not objects use ``"non-object"``
      - conversation_records_failed: how many records of the
        conversation — ``user`` and ``assistant`` records, queued
        messages — raised while being converted. They are counted in
        ``conversion_errors`` too, where a queued message is one
        ``attachment`` among the others.
      - parse_errors: count of lines that failed to parse as JSON
      - skipped_bookkeeping: {type: count} for BOOKKEEPING_TYPES records
      - conversion_errors: {record_type: count} for records whose own
        ``type`` was recognized but whose content raised while being
        converted (e.g. an unparseable timestamp), plus ``"non-object"``
        for a valid JSON line that is not a record object — the line is
        skipped rather than aborting the whole file, and never
        logged/reported by its content (only its type name and location).
      - media_blocks_replaced: how many base64 media blocks (images,
        documents) were replaced by a pointer sentence in the records that
        became rows (see ``_replace_media_blocks``).
    """
    original_session_id = path.stem
    record_type_counts: Dict[str, int] = {}
    skipped_bookkeeping: Dict[str, int] = {}
    conversion_errors: Dict[str, int] = {}
    parse_errors = 0
    media_blocks_replaced = 0
    last_compact_boundary_line: Optional[int] = None
    boundaries_counted = 0
    boundaries_not_counted = 0
    # (file_line_no, source_kind, from a sidechain record, draft). Put in
    # the order of the lines once the file is read (an assistant turn is
    # staged last, with the line of its first record); the sort is stable,
    # so the rows of one record (a tool_result and its sibling primary
    # row) keep the order they were staged in.
    staged: List[Tuple[int, str, bool, Dict[str, Any]]] = []
    # How many user/assistant records the file holds, by whether they are
    # sidechain records. A file that holds both kinds is a main transcript
    # with a sub-agent's records inside (see the end of this function).
    conversation_records = {False: 0, True: 0}
    conversation_records_failed = 0
    # (message.id, sidechain) -> the assistant turn being assembled from
    # its records (see _add_record_to_turn), in order of first appearance.
    # A turn never crosses a compaction boundary: at each boundary the turns
    # assembled so far are closed (moved to closed_turns), and an id met
    # again after it starts a new turn.
    turns: Dict[Any, Dict[str, Any]] = {}
    closed_turns: List[Dict[str, Any]] = []
    # A boundary counts once its summary is met. Until then it waits: its
    # line, and the turns assembled before it, which are closed when the
    # summary comes and given back to ``turns`` when it never does (see
    # _turns_rejoined).
    waiting_boundary_line: Optional[int] = None
    turns_before_waiting_boundary: Dict[Any, Dict[str, Any]] = {}
    # The first ``user`` record that speaks after the boundary that waits
    # (see _speaks_after_boundary, which needs to know whether the
    # boundary record is a sidechain one): whether it has been met
    # (without the flag, only that one can be the summary, see
    # _is_compact_summary), and its line when it was not the summary
    # (named in the warning if the boundary never counts). A flagged
    # summary closes that place too, whatever it says: the boundary has
    # its summary record, and no other is looked for by its text.
    waiting_boundary_is_sidechain = False
    first_speaker_met_after_waiting_boundary = False
    ordinary_first_user_line: Optional[int] = None
    # The ids named by the tool results read since the last boundary that
    # counts: text written under a ``message.id`` after a result of one of
    # that turn's calls starts a new row (see _add_record_to_turn).
    answered_call_ids: set = set()

    with path.open("r", encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                parse_errors += 1
                continue
            if not isinstance(record, dict):
                record_type_counts[NON_OBJECT_RECORD_TYPE] = (
                    record_type_counts.get(NON_OBJECT_RECORD_TYPE, 0) + 1
                )
                conversion_errors[NON_OBJECT_RECORD_TYPE] = (
                    conversion_errors.get(NON_OBJECT_RECORD_TYPE, 0) + 1
                )
                logger.warning(
                    "Skipping non-object JSON value at %s:%d. Record content is never logged.",
                    path,
                    line_no,
                )
                continue

            rtype = record.get("type", "unknown")
            record_type_counts[rtype] = record_type_counts.get(rtype, 0) + 1

            if rtype == "system" and record.get("subtype") == COMPACT_BOUNDARY_SUBTYPE:
                if waiting_boundary_line is not None:
                    # The marker before this one never got its summary: it
                    # was not a boundary, and cut no turn.
                    turns = _turns_rejoined(turns_before_waiting_boundary, turns)
                    boundaries_not_counted += 1
                    _warn_of_boundary_without_summary(path, waiting_boundary_line, ordinary_first_user_line)
                waiting_boundary_line = line_no
                waiting_boundary_is_sidechain = _is_sidechain(record)
                turns_before_waiting_boundary = turns
                turns = {}
                first_speaker_met_after_waiting_boundary = False
                ordinary_first_user_line = None
            # The summary of the boundary that waits, when this record is
            # it. Whether it makes that boundary count is known once the
            # record is converted (below).
            is_summary = False
            if waiting_boundary_line is not None and rtype == "user":
                first_to_speak = not first_speaker_met_after_waiting_boundary and _speaks_after_boundary(
                    record, boundary_is_sidechain=waiting_boundary_is_sidechain
                )
                is_summary = _is_compact_summary(record, first_to_speak_after_boundary=first_to_speak)
                if first_to_speak and not is_summary:
                    ordinary_first_user_line = line_no
                if first_to_speak or is_summary:
                    first_speaker_met_after_waiting_boundary = True

            # Media blocks go before the record is converted; they are
            # counted once it is.
            media_blocks_here = 0
            if rtype in CONVERSATIONAL_TYPES or rtype in ANNOTATION_TYPES:
                media_blocks_here = _replace_media_blocks(
                    record, _usable_id(record.get("uuid")), only=STORED_RECORD_KEYS
                )

            sidechain = _is_sidechain(record)
            if rtype in CONVERSATIONAL_TYPES:
                conversation_records[sidechain] += 1
                try:
                    turn_id = _assistant_turn_id(record)
                    if turn_id is None:
                        line_drafts = _record_to_message_drafts(record)
                    else:
                        line_drafts = _add_record_to_turn(
                            turns,
                            (turn_id, sidechain),
                            record,
                            line_no,
                            waiting_turns=turns_before_waiting_boundary,
                            closed_turns=closed_turns,
                            answered_call_ids=answered_call_ids,
                        )
                except Exception as exc:  # noqa: BLE001 - one bad record must not abort the whole file
                    conversion_errors[rtype] = conversion_errors.get(rtype, 0) + 1
                    conversation_records_failed += 1
                    logger.warning(
                        "Skipping unconvertible %s record at %s:%d (%s). "
                        "Record content is never logged.",
                        rtype, path, line_no, type(exc).__name__,
                    )
                    line_drafts = None
                if is_summary and _summary_makes_its_boundary_count(line_drafts):
                    # Lines are read in order: the last assignment wins.
                    last_compact_boundary_line = waiting_boundary_line
                    boundaries_counted += 1
                    # Merged into a turn from before the boundary, the records
                    # of a turn that follows it would be stored with the old
                    # conversation, and never replayed.
                    closed_turns.extend(turns_before_waiting_boundary.values())
                    waiting_boundary_line = None
                    turns_before_waiting_boundary = {}
                    # A result read before a boundary answered a turn that
                    # ends there.
                    answered_call_ids.clear()
                if line_drafts is None:
                    continue
                answered_call_ids.update(
                    call_id
                    for draft in line_drafts
                    if draft.get("role") == "tool" and (call_id := _usable_id(draft.get("tool_call_id")))
                )
                for draft in line_drafts:
                    staged.append((line_no, KIND_CONVERSATION, sidechain, draft))
                media_blocks_replaced += media_blocks_here
            elif rtype in ANNOTATION_TYPES:
                try:
                    # Words delivered in the middle of a turn are the
                    # conversation; every other annotation record is the
                    # harness around it.
                    queued_drafts = _queued_message_drafts(record)
                    draft = None if queued_drafts else _annotation_record_to_draft(record)
                except Exception as exc:  # noqa: BLE001 - one bad record must not abort the whole file
                    conversion_errors[rtype] = conversion_errors.get(rtype, 0) + 1
                    if _is_queued_message(record):
                        conversation_records_failed += 1
                    logger.warning(
                        "Skipping unconvertible %s record at %s:%d (%s). "
                        "Record content is never logged.",
                        rtype, path, line_no, type(exc).__name__,
                    )
                    continue
                for queued_draft in queued_drafts:
                    staged.append((line_no, KIND_CONVERSATION, sidechain, queued_draft))
                if draft is not None:
                    staged.append((line_no, KIND_HARNESS, sidechain, draft))
                if queued_drafts or draft is not None:
                    media_blocks_replaced += media_blocks_here
            elif rtype in BOOKKEEPING_TYPES:
                skipped_bookkeeping[rtype] = skipped_bookkeeping.get(rtype, 0) + 1
            else:
                # Unknown top-level record type — count it as bookkeeping
                # too rather than silently ignoring it (zero-loss at the
                # accounting level).
                skipped_bookkeeping[rtype] = skipped_bookkeeping.get(rtype, 0) + 1

    if waiting_boundary_line is not None:
        # The last marker of the file has no summary after it.
        turns = _turns_rejoined(turns_before_waiting_boundary, turns)
        boundaries_not_counted += 1
        _warn_of_boundary_without_summary(path, waiting_boundary_line, ordinary_first_user_line)

    # Each assistant turn is one primary row, placed at the line of its
    # first record, with the date of that record.
    for turn in [*closed_turns, *turns.values()]:
        primary = _primary_draft(turn["role"], turn["timestamp"], turn["parts"])
        if primary is not None:
            staged.append((turn["line_no"], KIND_CONVERSATION, turn["sidechain"], primary))

    # Side conversations stay out of a main conversation. Old Claude Code
    # versions wrote the records of a sub-agent inside the main transcript,
    # each with ``isSidechain: true``: in a file that holds user/assistant
    # records both with and without the flag, what comes from a flagged
    # record is the harness's (kept, never replayed). In a file where every
    # one of them carries it — a sub-agent's own transcript — they are the
    # conversation.
    sidechain_is_harness = bool(conversation_records[False] and conversation_records[True])

    # The order of the file, for every row. Never the dates: they do not
    # say the order (a message kept by a compaction is written again after
    # the summary with the date it had), and the rows are replayed in the
    # order they are stored. The replies of tool calls are placed behind
    # their calls later, on this order (_replies_follow_their_calls).
    staged.sort(key=lambda item: item[0])
    message_drafts: List[Dict[str, Any]] = []
    for line_no, source_kind, sidechain, draft in staged:
        draft["source_line"] = line_no
        draft["source_kind"] = KIND_HARNESS if sidechain and sidechain_is_harness else source_kind
        message_drafts.append(draft)

    return {
        "message_drafts": message_drafts,
        "last_compact_boundary_line": last_compact_boundary_line,
        "boundaries_counted": boundaries_counted,
        "boundaries_not_counted": boundaries_not_counted,
        "original_session_id": original_session_id,
        "record_type_counts": record_type_counts,
        "conversation_records_failed": conversation_records_failed,
        "parse_errors": parse_errors,
        "skipped_bookkeeping": skipped_bookkeeping,
        "conversion_errors": conversion_errors,
        "media_blocks_replaced": media_blocks_replaced,
    }


# ── Title / id generation ─────────────────────────────────────────────

def project_dir_short(project_dir_name: str, max_segments: int = 2) -> str:
    """Derive a short, human-scannable project label from a Claude Code
    project directory name (the mangled ``cwd`` — ``/`` replaced by ``-``,
    e.g. ``-Users-alice-code-myproject``).

    This is a lossy, best-effort transform (the mangling is itself lossy —
    a real dash in a directory name is indistinguishable from a mangled
    slash) documented as a judgment call: keep the last ``max_segments``
    hyphen-separated tokens (the example gives "code-myproject"), which
    in the common single-hyphen-repo-name case reconstructs the real
    project name.
    Collisions from this shortening are handled uniformly by the title
    collision-counter logic, not by trying to make this perfectly precise.
    """
    name = project_dir_name.lstrip("-")
    segments = [s for s in name.split("-") if s]
    if not segments:
        return project_dir_name or "unknown"
    return "-".join(segments[-max_segments:])


TITLE_LIMIT = 80  # Hermes takes 100 characters; the rest is room for " #N"


def titles_of(source_dir: Path) -> Dict[str, str]:
    """The titles the conversations had where they come from, by ``<folder>/<file>``, from the index that
    ``saveself convert`` leaves beside the transcripts; {} when there is none (Claude Code's own folder)."""
    try:
        entries = json.loads((source_dir / "outside-the-thread" / "conversations.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    titles: Dict[str, str] = {}
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        title, file, source = entry.get("title") or entry.get("name"), entry.get("file"), entry.get("source")
        if not all(isinstance(value, str) and value.strip() for value in (title, file, source)):
            continue
        words = "".join(ch if ch.isprintable() else " " for ch in _without_lone_surrogates(title)[0]).split()
        if words:
            titles[f"-{source}/{file.rsplit('/', 1)[-1]}"] = " ".join(words)[:TITLE_LIMIT].rstrip()
    return titles


def _mark_of(original_path: str) -> str:
    """Twelve characters that only this transcript has, always the same ones."""
    return hashlib.sha256(original_path.encode("utf-8", "surrogatepass")).hexdigest()[:12]


def generate_hermes_session_id(origin_dt: datetime, original_path: str) -> str:
    """A Hermes-shaped session id that says which transcript it comes from.

    The breadcrumb in ``model_config`` says it too, but Hermes rewrites
    ``model_config`` when a session is opened: the id is what stays, so a
    second import still knows the conversation."""
    return f"session_{origin_dt.strftime('%Y%m%d_%H%M%S')}_{_mark_of(original_path)}"


class ConversationTooLongForThisHermes(Exception):
    """The store has a limit for one imported session, and this one is over
    it. Nothing of it was written."""


class DeletedInHermes(Exception):
    """The person deleted this session in Hermes, and Hermes does not take
    a deleted session back. Nothing was written."""


class SessionRefusedByTheStore(Exception):
    """The store looked at the session and refused it. Nothing of it was
    written, and the reason it gives is not repeated: it can quote what the
    conversation holds."""


class StorageInterface:
    """The store of Hermes 1.1 and later, where ``SessionDB`` is a façade
    without a connection, and leaves in 1.3.

    A session goes in through ``maintenance.import_sessions``, the public
    way in for a whole session: one write, with the dates, the tool calls,
    the reasoning, and the rows kept out of the replay. What the importer
    looks up (was this file imported already, is this title taken) is read
    on a connection of its own, which cannot write.
    """

    def __init__(self, db_path: Path) -> None:
        db_path = Path(db_path)
        if db_path.name != "state.db":
            raise ValueError("this version of Hermes opens a file named state.db only")
        self._handle = persistence_assembly.open_persistence(
            persistence_assembly.profile_scope(home=db_path.parent), eager=True
        )
        self._store = self._handle.__enter__()
        try:
            self._conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
            self._conn.row_factory = sqlite3.Row
        except BaseException:
            self._handle.__exit__(None, None, None)
            raise

    def close(self) -> None:
        self._conn.close()
        self._handle.__exit__(None, None, None)

    def free_title(self, base_title: str, max_attempts: int = 1000) -> Tuple[Optional[str], int]:
        """What ``set_title_with_collision_handling`` returns, before the write."""
        for n in range(1, max_attempts + 1):
            candidate = base_title if n == 1 else f"{base_title} #{n}"
            if self._conn.execute("SELECT 1 FROM sessions WHERE title = ?", (candidate,)).fetchone() is None:
                return candidate, n - 1
        return None, max_attempts

    def add(self, session: Dict[str, Any]) -> None:
        """Write *session* whole, or raise with nothing written."""
        from persistence.housekeeping import maintenance

        size = len(json.dumps(session, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if (
            len(session["messages"]) > maintenance.IMPORT_MAX_MESSAGES_PER_SESSION
            or size > maintenance.IMPORT_MAX_SESSION_BYTES
        ):
            raise ConversationTooLongForThisHermes()
        result = self._store.maintenance.import_sessions([session])
        if not result.ok and result.errors and all(isinstance(error, str) for error in result.errors):
            raise DeletedInHermes()  # the one refusal the store gives as a sentence, not as an entry
        if not result.ok or tuple(result.imported_ids) != (session["id"],):
            raise SessionRefusedByTheStore()


def open_store(db_path: Path) -> Any:
    """The store at *db_path*, the way the Hermes this runs in opens it."""
    return SessionDB(db_path=db_path) if persistence_assembly is None else StorageInterface(db_path)


def set_title_with_collision_handling(
    db: SessionDB, session_id: str, base_title: str, max_attempts: int = 1000
) -> Tuple[Optional[str], int]:
    """Set *session_id*'s title to *base_title*, appending `` #N`` on
    collision (set_session_title raises ValueError on a title already in
    use — recon §2.3: there is no bulk insert-or-skip path).

    Returns (title_used_or_None, collision_count). If every attempt up to
    max_attempts collides (pathological), returns (None, max_attempts) and
    the session is left untitled rather than failing the whole import —
    losing a title is not losing data.
    """
    for n in range(1, max_attempts + 1):
        candidate = base_title if n == 1 else f"{base_title} #{n}"
        try:
            db.set_session_title(session_id, candidate)
            return candidate, n - 1
        except ValueError:
            continue
    logger.warning(
        "Exhausted %d title collision attempts for session %s; leaving title unset.",
        max_attempts, session_id,
    )
    return None, max_attempts


# ── Idempotence lookup ─────────────────────────────────────────────────

def lookup_existing_import(db: SessionDB, original_path: str) -> Optional[str]:
    """Return the Hermes session id already carrying this original file path
    in its breadcrumb, or None if not yet imported.

    Keyed on ``original_path`` (the absolute source file path), NOT on
    ``original_session_id`` (the filename stem). The two are usually the
    same identity, but not always: most Claude Code transcripts are named
    ``{uuid}.jsonl`` (a globally unique stem), but background-workflow
    journals are named ``subagents/workflows/{wf_id}/journal.jsonl`` — a
    FIXED basename repeated under many different workflow directories (43
    distinct files named exactly "journal.jsonl" were found in the real
    corpus this importer was validated against). Since ``path.stem`` is
    "journal" for every one of them, keying idempotence on
    original_session_id would treat the 2nd-43rd such files as duplicates
    of the 1st and silently skip real, distinct content — a zero-loss
    violation caught empirically during the dry-run at full scale.
    ``original_path`` is unique by construction (no two files share an
    absolute path), so it is the correct dedup key; original_session_id
    remains in the breadcrumb purely as descriptive provenance.

    Raw SQL against ``db._conn`` (no public SessionDB method exposes a
    breadcrumb lookup by an arbitrary model_config field) — safe here
    because this script is the sole writer/reader of the target copy for
    the duration of one run, same-repo code reaching into an internal
    connection it already owns, not a black-box external consumer.
    """
    row = db._conn.execute(
        "SELECT id FROM sessions WHERE source = ? "
        "AND json_extract(COALESCE(model_config, '{}'), '$.original_path') = ? "
        "LIMIT 1",
        (IMPORT_SOURCE, original_path),
    ).fetchone() or db._conn.execute(  # opened in Hermes since: the breadcrumb is gone, the id is not
        "SELECT id FROM sessions WHERE id GLOB 'session_*' AND substr(id, -12) = ? LIMIT 1",
        (_mark_of(original_path),),
    ).fetchone()
    return row["id"] if row else None


def _size_at_import(db: SessionDB, hermes_session_id: str) -> Optional[int]:
    """The size in bytes the transcript of the imported session
    *hermes_session_id* had when it was imported (``original_size`` in its
    breadcrumb), or None when the breadcrumb holds none: the session was
    imported before sizes were recorded, and there is nothing to compare
    with. Same raw read as ``lookup_existing_import``."""
    row = db._conn.execute(
        "SELECT json_extract(COALESCE(model_config, '{}'), '$.original_size') AS original_size "
        "FROM sessions WHERE id = ?",
        (hermes_session_id,),
    ).fetchone()
    size = row["original_size"] if row else None
    return size if isinstance(size, int) else None


def _title_of(db: SessionDB, hermes_session_id: str) -> Optional[str]:
    """The title the session has in Hermes now."""
    row = db._conn.execute("SELECT title FROM sessions WHERE id = ?", (hermes_session_id,)).fetchone()
    return row["title"] if row else None


# ── Replayable content ─────────────────────────────────────────────────

def _text_of_plain_text_blocks(content: Any) -> Optional[str]:
    """The text of *content* when it is a list of plain text blocks —
    ``{"type": "text", "text": <str>}`` with nothing else on them — joined
    the way a turn's text blocks are; None for any other shape."""
    if not isinstance(content, list):
        return None
    for block in content:
        if not isinstance(block, dict) or set(block) != {"type", "text"}:
            return None
        if block["type"] != "text" or not isinstance(block["text"], str):
            return None
    return "\n\n".join(block["text"] for block in content if block["text"])


def _replayable_content(content: Any) -> str:
    """Return *content* as the string that is stored, so the row can be
    replayed.

    Hermes' own rows always carry a string in ``content`` (empty when the
    turn has no text). Two things would break that:

      * no content — an assistant record made only of tool_use/thinking
        blocks, a tool_result with nothing in it, a system record without
        a ``content`` field. Stored as NULL it comes back from
        ``get_messages_as_conversation`` as ``content: None`` and the
        provider refuses the whole resumed request. Nothing is lost by
        the empty string: there was no text.
      * a content that is not text — a tool_result holding a list of the
        vendor's blocks (a tool reference; a base64 image is already a
        text block by then, see ``_replace_media_blocks``), a record whose
        content is a dict. ``SessionDB.append_message`` keeps a dict or a
        list whole (``_encode_content``, its own multimodal messages) and
        replay hands it back as it was (``_decode_content``), so the
        conversion has to happen here, before the row is written. A list
        of plain text blocks is its text; any other shape is kept whole
        as JSON text.
    """
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    text = _text_of_plain_text_blocks(content)
    if text is not None:
        return text
    return json.dumps(content, ensure_ascii=False)


# ── Valid UTF-8 ────────────────────────────────────────────────────────

def _without_lone_surrogates(value: Any) -> Tuple[Any, int]:
    """Return *value* with every lone surrogate replaced by U+FFFD, and how
    many were replaced. A list or a dict is walked to any depth (keys
    included); anything that is not a string is returned as it is."""
    if isinstance(value, str):
        if value.isascii():  # most of a transcript, at no cost
            return value, 0
        return LONE_SURROGATE.subn(REPLACEMENT_CHARACTER, value)
    if isinstance(value, list):
        cleaned = [_without_lone_surrogates(item) for item in value]
        return [item for item, _ in cleaned], sum(count for _, count in cleaned)
    if isinstance(value, dict):
        result: Dict[Any, Any] = {}
        replaced = 0
        for key, item in value.items():
            key, in_key = _without_lone_surrogates(key)
            item, in_item = _without_lone_surrogates(item)
            result[key] = item
            replaced += in_key + in_item
        return result, replaced
    return value, 0


def _has_lone_surrogate(value: Any) -> bool:
    """True when a string of *value* (walked like
    ``_without_lone_surrogates``) holds a lone surrogate."""
    return _without_lone_surrogates(value)[1] > 0


def _storable_row(draft: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    """The ``append_message`` arguments that hold the text of *draft*, and
    how many lone surrogates were replaced in them.

    Every string that reaches the store is valid UTF-8: the content, the
    reasoning, the tool name, the tool call id, and every string inside the
    tool calls (their ``arguments`` JSON text included). A transcript can
    hold half of a surrogate pair (an emoji cut in two, written as one JSON
    escape): SQLite refuses to bind it, and the JSON columns would hand it
    back on replay. ``reasoning_details`` is never among them: a thought is
    stored as text only (see ``_primary_draft``).
    """
    return _without_lone_surrogates(
        {
            "role": draft.get("role") or "unknown",
            "content": _replayable_content(draft.get("content")),
            "tool_name": draft.get("tool_name"),
            "tool_calls": draft.get("tool_calls"),
            "tool_call_id": draft.get("tool_call_id"),
            "reasoning": draft.get("reasoning"),
        }
    )


# ── What is kept without being replayed ────────────────────────────────

def _is_before_boundary(draft: Dict[str, Any], boundary_line: Optional[int]) -> bool:
    """True for a conversation row whose source record sits before the last
    compaction boundary of its transcript (never true without a boundary).
    From the boundary on, starting with the summary record that follows it,
    rows are what the model still had in context."""
    return (
        boundary_line is not None
        and draft["source_kind"] == KIND_CONVERSATION
        and draft["source_line"] < boundary_line
    )


def _usable_id(value: Any) -> Optional[str]:
    """A tool-call id is a non-empty string. Anything else is no id at all
    (and, not being an id, is never echoed in a violation)."""
    return value if isinstance(value, str) and value else None


def _compacted_call_ids(drafts: List[Dict[str, Any]], boundary_line: Optional[int]) -> set:
    """The ids of the tool calls that go away with the old conversation:
    those of the assistant rows before the last compaction boundary."""
    return {
        call_id
        for draft in drafts
        if _is_before_boundary(draft, boundary_line)
        for call in draft.get("tool_calls") or []
        if (call_id := _usable_id(call.get("id")))
    }


def _is_stranded_tool_reply(draft: Dict[str, Any], compacted_call_ids: set) -> bool:
    """True for a tool reply that sits after the last compaction boundary
    while its call sits before it (the session was compacted while the tool
    ran). Replayed, it would answer a call the model no longer has: it is
    stored with the old conversation, next to its call. Only a tool reply
    carries a ``tool_call_id``, and one that names no call is never one of
    these (*compacted_call_ids* holds usable ids only). The caller takes an
    id out of *compacted_call_ids* once a replayed row has made a call of
    that id (``_placed_rows``)."""
    return draft.get("tool_call_id") in compacted_call_ids


def _has_nothing_to_send_back(draft: Dict[str, Any]) -> bool:
    """True for a row that would be an empty message on replay:

      * an assistant row with no text and no tool call — a turn made of
        thinking only, or of blank text (replay strips it to nothing).
        Some providers refuse an empty assistant message; its reasoning
        stays in the table;
      * a user row with no words — blank text, in a string or in text
        blocks. The Anthropic messages protocol refuses a text block that
        is empty or only whitespace.

    The row is kept without being replayed. A tool reply is never one of
    these: a tool that printed nothing answered all the same, and its
    call needs that reply. Content of a shape that is not text is kept as
    its JSON text, and says something.
    """
    if draft.get("role") not in ("user", "assistant") or draft.get("tool_calls"):
        return False
    return not _has_words(draft.get("content"))


def _replay_place(draft: Dict[str, Any], boundary_line: Optional[int], compacted_call_ids: set) -> str:
    """Where the row of *draft* goes. Everything is kept, only the
    conversation is replayed; each row goes to exactly one of three places:

      * ``PLACE_NEVER_REPLAYED`` — a harness row, wherever it sits, or
        (from the boundary on) an assistant turn or a user row with
        nothing to send back;
      * ``PLACE_COMPACTED`` — a conversation row from before the last
        boundary, or a tool reply left after it while its call sits before
        it;
      * ``PLACE_LIVE`` — the conversation the model still had in context.
    """
    if draft["source_kind"] == KIND_HARNESS:
        return PLACE_NEVER_REPLAYED
    if _is_before_boundary(draft, boundary_line) or _is_stranded_tool_reply(draft, compacted_call_ids):
        return PLACE_COMPACTED
    if _has_nothing_to_send_back(draft):
        return PLACE_NEVER_REPLAYED
    return PLACE_LIVE


def _call_ids(draft: Dict[str, Any]) -> List[str]:
    """The usable ids of the tool calls of *draft*, each once, in call
    order (a call without an id is none of them)."""
    ids: List[str] = []
    for call in draft.get("tool_calls") or []:
        call_id = _usable_id(call.get("id")) if isinstance(call, dict) else None
        if call_id and call_id not in ids:
            ids.append(call_id)
    return ids


def _placed_rows(drafts: List[Dict[str, Any]], boundary_line: Optional[int]) -> List[Tuple[Dict[str, Any], str]]:
    """Each draft with the place its row goes to (``_replay_place``), in
    storage order.

    A reply found after the last boundary is stranded when its call sits
    before it — unless a row that is replayed has made a call of that id
    since (a turn written again after the compaction carries the ids it
    had): the reply is then that row's, and stays with it.
    """
    stranded_call_ids = _compacted_call_ids(drafts, boundary_line)
    placed: List[Tuple[Dict[str, Any], str]] = []
    for draft in drafts:
        place = _replay_place(draft, boundary_line, stranded_call_ids)
        if place == PLACE_LIVE:
            stranded_call_ids.difference_update(_call_ids(draft))
        placed.append((draft, place))
    return placed


def _replies_follow_their_calls(
    placed: List[Tuple[Dict[str, Any], str]]
) -> Tuple[List[Tuple[Dict[str, Any], str]], int, int]:
    """Order the replayed conversation of *placed* — (draft, place) pairs in
    storage order — so that each assistant row with tool calls is directly
    followed by the replies to those calls, one each. Returns the new list,
    how many rows were moved, and how many reply rows were added.

    A provider refuses a conversation in which anything stands between a
    call and its reply, or in which a call has none. A transcript holds
    both: Claude Code writes the body of a skill between two replies, words
    queued by the person land while a tool runs, a call is still in flight
    when the file is read.

      * The reply to a call is the tool row that names it: the first one
        after the call, else one stored before it. Rows are stored in the
        order of the file, so that one is a result written before its
        call: nothing Claude Code is known to write, and still the reply
        when a file holds it. (A result DATED before its call, by a clock
        set back, is written after it and is stored there: the dates
        place no row.) Each reply is stored right after its call, the
        replies of one row in the order they had. Every other row keeps
        its place among the others: the rows that sat between a call and
        its last reply are thereby stored after that reply.
      * A call that no tool row names gets a reply row made for it
        (``SYNTHETIC_TOOL_REPLY``, the call's id, the timestamp and source
        line of the call's row), stored after the real replies of its row.
        A result that IS in the transcript is never replaced by one,
        wherever it sits.
      * No timestamp is changed: replay reads rows in the order they were
        inserted (``ORDER BY id``), not by date. A moved row keeps the
        date of its record.

    Only the rows that are replayed are ordered this way (``PLACE_LIVE``).
    A row that is not — a harness row, the old conversation, an empty
    assistant turn — stays right behind the replayed row it followed. A
    conversation in which every reply already follows its call comes back
    as it was given.

    A row is counted as moved when it is stored after a row that came after
    it in *placed*: the rows that waited behind a reply, and a reply that
    was written before its call.
    """
    before_any: List[Tuple[Dict[str, Any], str]] = []
    behind: Dict[int, List[Tuple[Dict[str, Any], str]]] = {}
    live: List[Dict[str, Any]] = []
    for draft, place in placed:
        if place == PLACE_LIVE:
            live.append(draft)
        elif live:
            behind.setdefault(len(live) - 1, []).append((draft, place))
        else:
            before_any.append((draft, place))

    replies_by_call_id: Dict[str, List[int]] = {}
    for index, draft in enumerate(live):
        call_id = _usable_id(draft.get("tool_call_id")) if draft.get("role") == "tool" else None
        if call_id:
            replies_by_call_id.setdefault(call_id, []).append(index)

    taken: set = set()  # the tool rows that are the reply of a call
    replies_of: Dict[int, List[int]] = {}
    unanswered_of: Dict[int, List[str]] = {}
    for index, draft in enumerate(live):
        if draft.get("role") != "assistant":
            continue
        for call_id in _call_ids(draft):
            free = [k for k in replies_by_call_id.get(call_id, ()) if k not in taken]
            after = [k for k in free if k > index]
            if after:
                reply = after[0]
            elif free:
                reply = free[-1]
            else:
                unanswered_of.setdefault(index, []).append(call_id)
                continue
            taken.add(reply)
            replies_of.setdefault(index, []).append(reply)

    # The storage order: an index into *live*, or the draft of a reply row
    # made for a call that has none.
    order: List[Any] = []
    for index, draft in enumerate(live):
        if index in taken:
            continue  # stored right after its call
        order.append(index)
        order.extend(sorted(replies_of.get(index, ())))
        for call_id in unanswered_of.get(index, ()):
            order.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": SYNTHETIC_TOOL_REPLY,
                    "timestamp": draft["timestamp"],
                    "source_line": draft["source_line"],
                    "source_kind": KIND_CONVERSATION,
                }
            )

    added = sum(len(call_ids) for call_ids in unanswered_of.values())
    if not added and order == list(range(len(live))):
        return placed, 0, 0

    result = list(before_any)
    moved = 0
    furthest = -1
    for entry in order:
        if isinstance(entry, dict):
            result.append((entry, PLACE_LIVE))
            continue
        if entry < furthest:
            moved += 1
        furthest = max(furthest, entry)
        result.append((live[entry], PLACE_LIVE))
        result.extend(behind.get(entry, ()))
    return result, moved, added


def _add_synthetic_opener(placed: List[Tuple[Dict[str, Any], str]]) -> int:
    """Make the replayed conversation of *placed* — (draft, place) pairs in
    storage order — start with a user message, and return how many rows
    were added for that (0 or 1).

    When the first live row is not a user row, one user row holding
    ``SYNTHETIC_OPENER`` is put just before it, with that row's timestamp
    and source line: the dates of the session stay those of the
    transcript.

    When no row is live at all — every conversation row is a turn that is
    never replayed, or is stored with the old conversation — the same row
    is put after every other one, with the timestamp and source line of
    the last conversation row: it is the replay, alone. A session is
    never stored with nothing to replay; the person can go on from the
    opener, and what came before stays where it is. (*placed* always
    holds a conversation row: a file without one is not imported.)
    """

    def _opener_at(draft: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
        opener = {
            "role": "user",
            "content": SYNTHETIC_OPENER,
            "timestamp": draft["timestamp"],
            "source_line": draft["source_line"],
            "source_kind": KIND_CONVERSATION,
        }
        return opener, PLACE_LIVE

    for position, (draft, place) in enumerate(placed):
        if place != PLACE_LIVE:
            continue
        if draft.get("role") == "user":
            return 0
        placed.insert(position, _opener_at(draft))
        return 1
    last_conversation_draft = [draft for draft, _place in placed if draft["source_kind"] == KIND_CONVERSATION][-1]
    placed.append(_opener_at(last_conversation_draft))
    return 1


def _set_rows_inactive(conn: Any, session_id: str, row_ids: List[int], compacted: int) -> None:
    """``active = 0, compacted = <compacted>`` on *row_ids* of *session_id*,
    the id list sent in chunks. Runs inside the caller's write transaction."""
    for start in range(0, len(row_ids), ROW_ID_CHUNK):
        chunk = row_ids[start:start + ROW_ID_CHUNK]
        placeholders = ",".join("?" * len(chunk))
        conn.execute(
            "UPDATE messages SET active = 0, compacted = ? "
            f"WHERE session_id = ? AND id IN ({placeholders})",
            [compacted, session_id, *chunk],
        )


def _store_rows_out_of_replay(
    db: SessionDB,
    session_id: str,
    compacted_row_ids: List[int],
    never_replayed_row_ids: List[int],
    live_drafts: List[Dict[str, Any]],
) -> None:
    """Take rows out of the replay without losing any, in one write
    transaction:

      * *compacted_row_ids* are stored the way native compaction leaves the
        turns it summarized away (``SessionDB.archive_and_compact``):
        ``active = 0, compacted = 1`` — kept, still found by search;
      * *never_replayed_row_ids* (harness rows, assistant turns and user
        rows with nothing to send back) are stored ``active = 0`` with
        ``compacted`` set by
        ``HARNESS_ROWS_SEARCHABLE``;
      * the session's ``message_count``/``tool_call_count`` then describe
        the live set, as they do after a native compaction. *live_drafts*
        are the drafts of the rows that stay active.
    """
    live_messages = len(live_drafts)
    live_tool_calls = sum(len(d.get("tool_calls") or []) for d in live_drafts)
    never_replayed_compacted = 1 if HARNESS_ROWS_SEARCHABLE else 0

    def _do(conn):
        _set_rows_inactive(conn, session_id, compacted_row_ids, 1)
        _set_rows_inactive(conn, session_id, never_replayed_row_ids, never_replayed_compacted)
        conn.execute(
            "UPDATE sessions SET message_count = ?, tool_call_count = ? WHERE id = ?",
            (live_messages, live_tool_calls, session_id),
        )

    _store_write(db, _do)


# ── A session is written whole or not at all ───────────────────────────

def _store_write(db: Any, fn: Callable[[Any], Any]) -> Any:
    """Run ``fn(conn)`` as one write of the store: through the store's own
    ``_execute_write`` when it has one, else as a transaction of its own on
    the store's connection."""
    execute_write = getattr(db, "_execute_write", None)
    if execute_write is not None:
        return execute_write(fn)
    conn = db._conn
    conn.execute("BEGIN IMMEDIATE")
    try:
        result = fn(conn)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return result


def _remove_session(db: Any, session_id: str) -> None:
    """Remove the session *session_id* and its rows, in one write (the
    search index follows, through the triggers of the messages table)."""

    def _do(conn):
        conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    _store_write(db, _do)


@contextmanager
def _whole_or_not_at_all(db: Any, session_id: str) -> Iterator[None]:
    """What the block writes to the store for *session_id* is kept whole,
    or not at all when the block raises (anything, an interruption
    included).

    All the writes of the block make ONE SQLite transaction, committed when
    the block ends and rolled back when it raises. ``SessionDB`` sends
    every write through ``_execute_write``, which opens and commits a
    transaction of its own (and, every so many writes, checkpoints the WAL
    and merges the search index). For the time of the block that method is
    replaced, on this instance only, by one that runs the write inside the
    transaction opened here (and accepts, without using them, the other
    arguments a store may pass to its write method — another version of
    the store passes a ``patience_s``). Each write stays atomic (a savepoint): one
    that raises leaves nothing of itself, as in its own transaction — the
    title's collision retry relies on it. The store's lock is taken write
    by write, never across the block: it is not reentrant, and the store's
    read methods take it themselves.

    A store without ``_execute_write``, ``_conn`` or ``_lock`` (another
    version of it) cannot be driven this way. Its writes are then committed
    one by one, as they come, and when the block raises the session and its
    rows are removed, in one write.
    """
    if not all(hasattr(db, name) for name in ("_execute_write", "_conn", "_lock")):
        try:
            yield
        except BaseException:
            try:
                _remove_session(db, session_id)
            except Exception as exc:  # noqa: BLE001 - the failure of the import is the one to report
                logger.error(
                    "Could not remove the half-imported session %s (%s).", session_id, type(exc).__name__
                )
            raise
        return

    conn, lock = db._conn, db._lock

    def _write_inside(fn, *_args, **_kwargs):
        # Whatever else the store hands its own write method (the public
        # Hermes passes ``patience_s``, how long to wait for the write
        # lock) is taken and ignored: the transaction is already open, and
        # the lock is taken right here.
        with lock:
            conn.execute("SAVEPOINT saveself_write")
            try:
                result = fn(conn)
            except BaseException:
                conn.execute("ROLLBACK TO saveself_write")
                conn.execute("RELEASE saveself_write")
                raise
            conn.execute("RELEASE saveself_write")
            return result

    # An instance attribute hides the method of the class; taking it away
    # again gives the method back (or what the instance had before).
    nothing = object()
    previous = vars(db).get("_execute_write", nothing)
    with lock:
        conn.execute("BEGIN IMMEDIATE")
    db._execute_write = _write_inside
    try:
        yield
        with lock:
            conn.commit()
    except BaseException:
        with lock:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001 - the failure of the import is the one to report
                pass
        raise
    finally:
        if previous is nothing:
            del db._execute_write
        else:
            db._execute_write = previous


def _run_store_maintenance(db: Any) -> None:
    """Do once what the store does every so many writes: merge the search
    index (``optimize_fts``), then checkpoint the WAL
    (``_try_wal_checkpoint``) — through the store's own methods, when it
    has them. Neither runs inside the transaction of a session.

    Best effort: the sessions are already committed, so a step that fails
    is logged, by its type name, and the run goes on.
    """
    for name in ("optimize_fts", "_try_wal_checkpoint"):
        method = getattr(db, name, None)
        if method is None:
            continue
        try:
            method()
        except Exception as exc:  # noqa: BLE001 - maintenance is never fatal
            logger.warning(
                "Store maintenance step %s failed (%s). The import itself is complete.",
                name, type(exc).__name__,
            )


# ── Per-file import ────────────────────────────────────────────────────

def _counts_by_record_type(parsed: Dict[str, Any]) -> Dict[str, Any]:
    """What the report says a file that was read held: counts by record
    type, never what a record holds."""
    return {
        "record_type_counts": parsed["record_type_counts"],
        "parse_errors": parsed["parse_errors"],
        "skipped_bookkeeping": parsed["skipped_bookkeeping"],
        "conversion_errors": parsed["conversion_errors"],
    }


def _has_conversation_row(parsed: Dict[str, Any]) -> bool:
    """True when at least one row of the conversation came out of the
    file: a user, assistant or tool-reply row, not a row of the harness."""
    return any(draft["source_kind"] == KIND_CONVERSATION for draft in parsed["message_drafts"])


class NoConvertibleConversationRecord(Exception):
    """Not one conversation row could be built out of a transcript, and at
    least one of its conversation records — ``user`` or ``assistant``
    records, queued messages — failed conversion. The conversation was
    there and could not be read: an error, never a file without a
    conversation.

    The name is all the report and the log give of the error: it carries
    no text. ``counts`` is what the report entry of the file says it held
    (see ``_counts_by_record_type``).
    """

    def __init__(self, parsed: Dict[str, Any]) -> None:
        super().__init__()
        self.counts = _counts_by_record_type(parsed)


def _skipped_once_read(db: SessionDB, path: Path, parsed: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The report entry of a transcript that was read and is not imported,
    or None when it can be imported. Two cases, in this order:

      * it is already in the store: ``skipped_already_imported``, or
        ``skipped_already_imported_changed`` when the size of the file is
        no longer the one its breadcrumb recorded at import (Claude Code
        keeps writing a session into the same file; what was added since
        is not in the store). Size only: a file rewritten to the same
        number of bytes is not seen, and a breadcrumb without a size (an
        earlier import) claims nothing;
      * it holds no conversation: not one user, assistant or tool-reply
        row came out of it, and no record of the conversation failed
        conversion (``skipped_no_conversation``) — a workflow journal,
        whose records are events, a transcript made of harness records
        only, one whose conversation records hold nothing. No session is
        created for it. The entry still says what the file held, by
        record type. (A file that gives conversation rows none of which
        is replayed — a thought and nothing else — is a session all the
        same: what it holds is kept, and its replay is the opener alone,
        see ``_add_synthetic_opener``.)

    A file out of which no conversation row came because conversation
    records failed is neither: it is not skipped (see
    ``NoConvertibleConversationRecord``).

    Reads the store, never writes to it.
    """
    entry = {"path": str(path), "original_session_id": parsed["original_session_id"]}
    existing = lookup_existing_import(db, str(path))
    if existing:
        size_at_import = _size_at_import(db, existing)
        changed = size_at_import is not None and size_at_import != path.stat().st_size
        return {
            **entry,
            "status": "skipped_already_imported_changed" if changed else "skipped_already_imported",
            "hermes_session_id": existing,
            "title": _title_of(db, existing),
            "messages_inserted": 0,
        }
    if not _has_conversation_row(parsed) and not parsed["conversation_records_failed"]:
        return {
            **entry,
            "status": "skipped_no_conversation",
            "messages_inserted": 0,
            **_counts_by_record_type(parsed),
        }
    return None


def skip_one_subagent_transcript(path: Path) -> Dict[str, Any]:
    """The report entry of a file under ``subagents`` in a run that was
    not asked for the sub-agents (no ``--include-subagents``).

    The entry is made from the path alone. The file is not opened and the
    store is not looked up: where the file sits comes before what it
    holds. A file that cannot be read, a workflow journal, a sub-agent
    imported by an earlier run with the flag all get the same entry, and
    none of them can make the run fail or wait.
    """
    return {
        "path": str(path),
        "original_session_id": path.stem,
        "status": "skipped_subagent",
        "messages_inserted": 0,
    }


def _write_through_session_db(
    db: SessionDB, session_id: str, breadcrumb: Dict[str, Any], rows: List[Tuple[Dict[str, Any], Any, str]],
    live_drafts: List[Dict[str, Any]], dates: Tuple[Any, Any], base_title: str,
) -> Tuple[Optional[str], int]:
    """The session, every row, the flags, the dates and the title, in a
    Hermes older than 1.1: one transaction (see ``_whole_or_not_at_all``).
    A transcript that fails leaves nothing in the store, and is imported,
    not skipped, the next time. Returns the title and its collisions."""
    with _whole_or_not_at_all(db, session_id):
        db.create_session(session_id=session_id, source=IMPORT_SOURCE, model_config=breadcrumb, system_prompt=None)
        compacted_row_ids: List[int] = []
        never_replayed_row_ids: List[int] = []
        for row, timestamp, place in rows:
            row_id = db.append_message(session_id=session_id, timestamp=timestamp, **row)
            if place == PLACE_COMPACTED:
                compacted_row_ids.append(row_id)
            elif place == PLACE_NEVER_REPLAYED:
                never_replayed_row_ids.append(row_id)

        if compacted_row_ids or never_replayed_row_ids:
            _store_rows_out_of_replay(db, session_id, compacted_row_ids, never_replayed_row_ids, live_drafts)

        db.set_session_archived(session_id, True)

        # The dates of the stored rows, never the time of the import.
        _store_write(
            db,
            lambda conn: conn.execute(
                "UPDATE sessions SET started_at = ?, ended_at = ? WHERE id = ?", (*dates, session_id)
            ),
        )
        return set_title_with_collision_handling(db, session_id, base_title)


def _write_through_the_interface(
    db: StorageInterface, session_id: str, breadcrumb: Dict[str, Any], rows: List[Tuple[Dict[str, Any], Any, str]],
    live_drafts: List[Dict[str, Any]], dates: Tuple[Any, Any], base_title: str,
) -> Tuple[Optional[str], int]:
    """The same session, the same flags and the same dates, in Hermes 1.1
    and later. The store counts the replayed rows itself."""
    out_of_replay = {
        PLACE_COMPACTED: {"active": 0, "compacted": 1},
        PLACE_NEVER_REPLAYED: {"active": 0, "compacted": 1 if HARNESS_ROWS_SEARCHABLE else 0},
    }
    title, collisions = db.free_title(base_title)
    db.add({
        "id": session_id, "source": IMPORT_SOURCE, "model_config": breadcrumb, "title": title,
        "started_at": dates[0], "ended_at": dates[1], "archived": 1,
        "messages": [{**row, "timestamp": timestamp, **out_of_replay.get(place, {})} for row, timestamp, place in rows],
    })
    return title, collisions


def import_one_transcript(
    db: SessionDB, path: Path, import_run_id: str, own_title: Optional[str] = None
) -> Dict[str, Any]:
    """Import a single transcript file into *db* (a SessionDB already
    pointed at a non-live copy). Returns a metrics/verdict-only dict — no
    session content is ever included. Raises
    ``NoConvertibleConversationRecord`` for a file out of which no
    conversation row came because conversation records failed."""
    # The size goes into the breadcrumb, and is taken before the file is
    # read: a file that grows while it is read is then a file that changed
    # since its import, never one taken for up to date.
    original_size = path.stat().st_size
    parsed = parse_transcript_file(path)
    original_session_id = parsed["original_session_id"]

    skipped = _skipped_once_read(db, path, parsed)
    if skipped is not None:
        return skipped

    drafts = parsed["message_drafts"]
    if not _has_conversation_row(parsed):
        # Not skipped above: at least one record of the conversation
        # failed conversion, and not one row of it came out. Raised before
        # anything is written: nothing of the file is in the store.
        raise NoConvertibleConversationRecord(parsed)

    # At least one conversation row from here on: the dates of the session
    # are those of its rows, never the time of the import.
    min_ts = min(d["timestamp"] for d in drafts)
    max_ts = max(d["timestamp"] for d in drafts)
    origin_dt = datetime.fromtimestamp(min_ts, tz=timezone.utc)

    hermes_session_id = generate_hermes_session_id(origin_dt, str(path))
    project_short = project_dir_short(path.parent.name)
    session_id8 = original_session_id[:8]
    date_str = origin_dt.strftime("%Y-%m-%d")
    # The title it had is the one its person knows it by. Without one, where it comes from and its day.
    base_title = own_title or f"[CC] {project_short}/{session_id8} {date_str}"

    breadcrumb = {
        "imported_from": "claude_code",
        "original_session_id": original_session_id,
        "original_path": str(path),
        "original_size": original_size,
        "import_run_id": import_run_id,
        "import_date": datetime.now(timezone.utc).isoformat(),
    }

    # Everything is kept, only the conversation is replayed: each row
    # goes to exactly one of three places (see _replay_place). The
    # replayed conversation starts with a user message: when its first
    # row is not one, a row that says so is stored just before it, and
    # when nothing is replayed that row is stored last, as the replay.
    # In what is replayed, the replies to the calls of an assistant row
    # come right after it, one each (see _replies_follow_their_calls).
    boundary_line = parsed["last_compact_boundary_line"]
    placed = _placed_rows(drafts, boundary_line)
    placed, rows_moved_after_tool_replies, synthetic_tool_replies_added = _replies_follow_their_calls(placed)
    synthetic_openers_added = _add_synthetic_opener(placed)
    live_drafts = [draft for draft, place in placed if place not in (PLACE_COMPACTED, PLACE_NEVER_REPLAYED)]
    rows_compacted = sum(1 for _draft, place in placed if place == PLACE_COMPACTED)
    rows_never_replayed = sum(1 for _draft, place in placed if place == PLACE_NEVER_REPLAYED)
    rows = []
    lone_surrogates_replaced = 0
    for draft, place in placed:
        row, replaced = _storable_row(draft)
        lone_surrogates_replaced += replaced
        rows.append((row, draft["timestamp"], place))

    write = _write_through_the_interface if isinstance(db, StorageInterface) else _write_through_session_db
    try:
        used_title, collisions = write(
            db, hermes_session_id, breadcrumb, rows, live_drafts, (min_ts, max_ts), base_title
        )
    except ConversationTooLongForThisHermes:
        # Not an error of the file, and no reason to leave the others out:
        # it stays where it is, and it is counted and named.
        return {
            "path": str(path),
            "original_session_id": original_session_id,
            "status": "skipped_too_long",
            "messages_inserted": 0,
            "messages_in_it": len(placed),
            **_counts_by_record_type(parsed),
        }
    except DeletedInHermes:
        return {
            "path": str(path),
            "original_session_id": original_session_id,
            "status": "skipped_deleted",
            "messages_inserted": 0,
            **_counts_by_record_type(parsed),
        }

    return {
        "path": str(path),
        "original_session_id": original_session_id,
        "hermes_session_id": hermes_session_id,
        "status": "imported",
        # Every stored row, those the importer made included (the opener,
        # the reply rows of calls that had none).
        "messages_inserted": len(placed),
        "rows_active": len(live_drafts),
        "rows_compacted": rows_compacted,
        # Harness rows, plus the few assistant turns and user rows with
        # nothing to send back, stored the same way: the three counts
        # always add up to messages_inserted.
        "rows_harness_inactive": rows_never_replayed,
        # Every ``compact_boundary`` record of the file is in one of the
        # two. Counted: its summary followed it and made it count (the
        # replay starts at the last of them). Not counted: nothing
        # followed the marker, no summary was recognized after it, or
        # its summary said nothing; such a marker compacted nothing, and
        # only some of them give a warning line.
        "boundaries_counted": parsed["boundaries_counted"],
        "boundaries_not_counted": parsed["boundaries_not_counted"],
        # 1 when the replayed conversation did not start with a user row,
        # or held no row at all, and the opener was stored for that (it
        # is one of the active rows).
        "synthetic_openers_added": synthetic_openers_added,
        # In the replayed conversation: the rows stored after a row that
        # came after them (they sat between a call and its reply, or were a
        # reply written before its call), and the reply rows made for calls
        # whose result is nowhere in the transcript (they are active rows).
        "rows_moved_after_tool_replies": rows_moved_after_tool_replies,
        "synthetic_tool_replies_added": synthetic_tool_replies_added,
        # The active rows that are words delivered in the middle of a turn
        # (queued_command attachments). Those from before the last
        # compaction boundary are with the compacted rows, not here.
        "queued_messages_replayed": sum(1 for d in live_drafts if d.get("queued_message")),
        # The stored tool results marked as failed (``is_error: true`` on
        # their block), replayed or not.
        "tool_errors_marked": sum(1 for draft, _place in placed if draft.get("tool_error")),
        "lone_surrogates_replaced": lone_surrogates_replaced,
        "media_blocks_replaced": parsed["media_blocks_replaced"],
        "title": used_title,
        "title_collisions": collisions,
        "record_type_counts": parsed["record_type_counts"],
        "parse_errors": parsed["parse_errors"],
        "skipped_bookkeeping": parsed["skipped_bookkeeping"],
        "conversion_errors": parsed["conversion_errors"],
        "started_at": min_ts,
        "ended_at": max_ts,
    }


# ── Offline replay validator ───────────────────────────────────────────

def _is_function_shaped(call: Any) -> bool:
    """True when *call* has the native tool-call shape: ``{"type":
    "function", "function": {"name": <str>, "arguments": <str>}}`` (the
    ``id`` is checked separately)."""
    if not isinstance(call, dict) or call.get("type") != "function":
        return False
    function = call.get("function")
    if not isinstance(function, dict):
        return False
    name = function.get("name")
    return isinstance(name, str) and bool(name) and isinstance(function.get("arguments"), str)


def validate_replayable(messages: List[Dict[str, Any]]) -> List[str]:
    """List what would make a provider refuse this conversation on replay.

    *messages* is the list returned by
    ``SessionDB.get_messages_as_conversation``. The result is a list of
    human-readable violations; an empty list means replayable. Pure
    function: no database, no network.

    Content-safe by construction: a violation names the message's index in
    *messages* (0-based), its role, tool-call ids, and for rule 1 the type
    of the content (``dict``, ``list``…) — never content, reasoning, tool
    names or tool arguments.

    Rules:
      1. a message whose ``content`` is None or not a string (Hermes sends
         a dict or a list of blocks as it finds it);
      2. a ``tool`` message without ``tool_call_id``;
      3. a ``tool`` message whose ``tool_call_id`` was not announced by a
         tool call of an earlier assistant message;
      4. a second ``tool`` message answering a ``tool_call_id`` that was
         already answered;
      5. an assistant tool call with no ``id``, or not in the native
         function shape;
      6. a tool call whose reply does not follow it. After an assistant
         message with tool calls, the next messages must be the ``tool``
         replies to those calls, until each call is answered: a message of
         another role arriving before that is a violation, and so is a
         call still unanswered when the conversation ends. An unanswered
         call is reported once, where its replies stopped.
      7. a message whose ``content``, or whose tool calls, hold a lone
         surrogate (half of a surrogate pair): it cannot be encoded to
         UTF-8. Reported by index and role, nothing else.
      8. a first message that is not a ``user`` message. The Anthropic
         messages protocol refuses such a conversation, and nothing
         between the store and the provider adds the missing message.
         Reported by index and role, nothing else.
      9. a conversation with no message at all. There is nothing to
         replay: a resume would start from nothing, and that is not a
         clean replay.
     10. a tool call whose id was already used by another tool call, of
         the same assistant message or of an earlier one. An id names one
         call; one reply would close both. Reported once per message, by
         index and role, nothing else (a call without an id shares none).
     11. a ``user`` message, or an ``assistant`` message without tool
         calls, whose ``content`` is blank (empty, or whitespace only).
         The Anthropic messages protocol refuses a text block that is
         empty or only whitespace. Reported by index and role, nothing
         else. A ``tool`` reply is not concerned: its content may be
         empty.
    """
    if not messages:
        return ["the conversation has no message: nothing to replay"]

    violations: List[str] = []
    announced: set = set()
    answered_by: Dict[str, int] = {}
    # Rule 6: the calls of the last assistant tool-call message that have
    # no reply yet (in call order), and the index of that message.
    open_calls: List[str] = []
    open_since = -1

    def _still_unanswered() -> str:
        ids = ", ".join(repr(call_id) for call_id in open_calls)
        return f"tool call(s) {ids} of message {open_since} are still unanswered"

    for index, message in enumerate(messages):
        role = message.get("role")
        where = f"message {index} (role={role})"

        if index == 0 and role != "user":
            violations.append(f"{where}: the conversation does not start with a user message")

        content = message.get("content")
        if content is None:
            violations.append(f"{where}: content is None")
        elif not isinstance(content, str):
            violations.append(f"{where}: content is not a string ({type(content).__name__})")
        elif _has_lone_surrogate(content):
            violations.append(f"{where}: content holds a lone surrogate")
        elif not content.strip() and (role == "user" or (role == "assistant" and not message.get("tool_calls"))):
            violations.append(f"{where}: content is blank")
        if _has_lone_surrogate(message.get("tool_calls")):
            violations.append(f"{where}: a tool call holds a lone surrogate")

        if role != "tool" and open_calls:
            violations.append(f"{where}: arrives while {_still_unanswered()}")
            open_calls = []

        if role == "assistant":
            repeats_an_id = False
            for position, call in enumerate(message.get("tool_calls") or []):
                call_id = _usable_id(call.get("id")) if isinstance(call, dict) else None
                if call_id:
                    repeats_an_id = repeats_an_id or call_id in announced
                    announced.add(call_id)
                    if call_id not in open_calls:
                        open_calls.append(call_id)
                    open_since = index
                else:
                    violations.append(f"{where}: tool call {position} has no id")
                if not _is_function_shaped(call):
                    violations.append(
                        f"{where}: tool call {position} (id={call_id!r}) is not in the function shape"
                    )
            if repeats_an_id:
                violations.append(f"{where}: a tool call id was already used by another tool call")
        elif role == "tool":
            call_id = _usable_id(message.get("tool_call_id"))
            if not call_id:
                violations.append(f"{where}: no tool_call_id")
                continue
            if call_id not in announced:
                violations.append(
                    f"{where}: tool_call_id {call_id!r} was not announced by a tool call "
                    "of an earlier assistant message"
                )
            if call_id in answered_by:
                violations.append(
                    f"{where}: tool_call_id {call_id!r} was already answered by message "
                    f"{answered_by[call_id]}"
                )
            else:
                answered_by[call_id] = index
            if call_id in open_calls:
                open_calls.remove(call_id)

    if open_calls:
        violations.append(f"end of conversation: {_still_unanswered()}")

    return violations


# ── CLI ─────────────────────────────────────────────────────────────────

def default_import_run_id() -> str:
    return f"ccimport_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="valxos_saveself_import.py",
        description=(
            "SAVESELF importer — Claude Code transcripts to Hermes native "
            "session store. v1 has NO live-import mode: --db is hard-refused "
            "whenever it resolves to the live ~/.hermes/state.db. Exit 0: every "
            "transcript was imported, was already there, or was skipped by rule (a "
            "sub-agent without --include-subagents, a file without a conversation). "
            "Exit 1: at least one "
            "transcript could not be imported (the report says which, by "
            "error type). Exit 2: --db refused, or not a SQLite database, or "
            "--source not an existing directory."
        ),
    )
    p.add_argument(
        "--db", required=True,
        help=(
            "Path to a COPY of state.db to import into, in a directory of its own. "
            "NEVER the live path, nor a store kept beside the files of a Hermes home "
            "or profile (refused; the refusal names the file it found)."
        ),
    )
    p.add_argument(
        "--source", default=None,
        help=(
            "Claude Code projects dir, read-only (default ~/.claude/projects). "
            "It must be an existing readable directory: exit 2 otherwise."
        ),
    )
    p.add_argument(
        "--limit", type=int, default=None,
        help=(
            "Import only the first N eligible transcript files (for staged dry-runs); "
            "sub-agent transcripts skipped by default do not count."
        ),
    )
    p.add_argument(
        "--include-subagents", dest="include_subagents", action="store_true",
        help=(
            "Also import the transcripts of sub-agents (the files under a "
            "`subagents` directory of the source). By default only main sessions "
            "are imported, and those files are reported as skipped_subagent "
            "without being opened."
        ),
    )
    p.add_argument("--import-run-id", dest="import_run_id", default=None)
    p.add_argument(
        "--dry-run-report", dest="dry_run_report", default=None,
        help="Write the metrics/verdicts-only JSON report to this path.",
    )
    p.add_argument(
        "--validate-replay", dest="validate_replay", default=None, metavar="SESSION_ID",
        help=(
            "Import nothing: check that SESSION_ID in --db can be replayed to a "
            "provider (offline, see validate_replayable). Prints a JSON object "
            "{session_id, messages, violations} — a message count and "
            "index/role/id lines, never message text. Exit 0: no violation. "
            "Exit 3: violations. Exit 2: the check could not run (--db refused, "
            "absent or not readable as a Hermes database, a path holding #, ? "
            "or %%, session not found). --db is opened read-only."
        ),
    )
    return p


def summarize_results(
    results: List[Dict[str, Any]], *, import_run_id: str, source_dir: str, db_path: str
) -> Dict[str, Any]:
    imported = [r for r in results if r.get("status") == "imported"]
    # Already in the store, changed since or not: both are transcripts that
    # were already there. The changed ones are counted once more, apart.
    changed = [r for r in results if r.get("status") == "skipped_already_imported_changed"]
    skipped = [r for r in results if r.get("status") == "skipped_already_imported"] + changed
    skipped_subagent = [r for r in results if r.get("status") == "skipped_subagent"]
    skipped_no_conversation = [r for r in results if r.get("status") == "skipped_no_conversation"]
    errored = [r for r in results if r.get("status") == "error"]
    return {
        "import_run_id": import_run_id,
        "source_dir": source_dir,
        "db_path": db_path,
        "files_seen": len(results),
        "sessions_imported": len(imported),
        "sessions_skipped_already_imported": len(skipped),
        "files_changed_since_import": len(changed),
        "files_skipped_subagent": len(skipped_subagent),
        "files_skipped_no_conversation": len(skipped_no_conversation),
        "files_skipped_too_long": sum(1 for r in results if r.get("status") == "skipped_too_long"),
        "files_skipped_deleted": sum(1 for r in results if r.get("status") == "skipped_deleted"),
        "files_errored": len(errored),
        "messages_inserted_total": sum(r.get("messages_inserted", 0) for r in imported),
        "rows_active_total": sum(r.get("rows_active", 0) for r in imported),
        "rows_compacted_total": sum(r.get("rows_compacted", 0) for r in imported),
        "rows_harness_inactive_total": sum(r.get("rows_harness_inactive", 0) for r in imported),
        "boundaries_counted_total": sum(r.get("boundaries_counted", 0) for r in imported),
        "boundaries_not_counted_total": sum(r.get("boundaries_not_counted", 0) for r in imported),
        "synthetic_openers_added_total": sum(r.get("synthetic_openers_added", 0) for r in imported),
        "rows_moved_after_tool_replies_total": sum(r.get("rows_moved_after_tool_replies", 0) for r in imported),
        "synthetic_tool_replies_added_total": sum(r.get("synthetic_tool_replies_added", 0) for r in imported),
        "queued_messages_replayed_total": sum(r.get("queued_messages_replayed", 0) for r in imported),
        "tool_errors_marked_total": sum(r.get("tool_errors_marked", 0) for r in imported),
        "lone_surrogates_replaced_total": sum(r.get("lone_surrogates_replaced", 0) for r in imported),
        "media_blocks_replaced_total": sum(r.get("media_blocks_replaced", 0) for r in imported),
        "files": results,
    }


def run_validate_replay(target_db: Path, session_id: str) -> int:
    """``--validate-replay``: check one session of *target_db* for replay
    violations. The caller has already applied the live-path refusal.

    Three outcomes, three exit codes — a check that could not run is never
    reported as a clean one:
      * 0 — the session exists and has no violation;
      * 3 — the session exists and has violations;
      * 2 — nothing was checked: the database file is absent, it cannot be
        read as a Hermes state database (an empty file, a file that is not
        SQLite, a database without the expected tables or columns), its
        resolved path holds ``#``, ``?`` or ``%`` (the store's read-only
        open would read another file), or the session id is not in it. One
        line on stderr says which.

    The validator never writes to the database. It is opened read-only
    (``SessionDB(read_only=True)``: no schema creation, no migration, no
    write lock), so a file that is not a Hermes database is left byte for
    byte as it was, and an absent one is not created. One thing SQLite
    itself may still do: reading a database in WAL mode, it creates that
    database's ``-shm``/``-wal`` companion files next to it if they are
    not there, and a read-only connection leaves them behind.

    stdout carries the JSON report only in the first two cases: a message
    COUNT and metadata-only violation lines, never message text.
    """
    db_file = target_db.expanduser()
    if not db_file.exists():
        print(f"[CANNOT VALIDATE] {target_db} does not exist. Nothing was created.", file=sys.stderr)
        return 2

    # The store's read-only open builds a ``file:`` URI from the path as it
    # is, unencoded. In a URI ``#`` starts a fragment, ``?`` a query and
    # ``%`` an escape: with one of them in the path the store opens another
    # file (``state#1.db`` is read as ``state``), and the verdict would be
    # that file's. The store is given the resolved path, and a resolved
    # path holding one of the three is not checked at all.
    resolved_db_file = db_file.resolve()
    if any(character in str(resolved_db_file) for character in URI_UNSAFE_PATH_CHARACTERS):
        print(
            f"[CANNOT VALIDATE] {target_db} resolves to a path holding '#', '?' or '%' "
            f"({resolved_db_file}), which the store's read-only open cannot address: it would "
            "read another file. Copy or rename the file, then run the check again.",
            file=sys.stderr,
        )
        return 2

    try:
        db = SessionDB(db_path=resolved_db_file, read_only=True)
        try:
            session = db.get_session(session_id)
            messages = db.get_messages_as_conversation(session_id) if session is not None else []
        finally:
            db.close()
    except sqlite3.Error as exc:
        # Type name only: the house rule of this file is that an exception's
        # own text never reaches a log line or the terminal.
        print(
            f"[CANNOT VALIDATE] {target_db} could not be read as a Hermes state database "
            f"({type(exc).__name__}). The file was not modified.",
            file=sys.stderr,
        )
        return 2
    if session is None:
        print(f"[CANNOT VALIDATE] session {session_id} is not in {target_db}.", file=sys.stderr)
        return 2

    violations = validate_replayable(messages)
    print(json.dumps({"session_id": session_id, "messages": len(messages), "violations": violations}, indent=2))
    return 3 if violations else 0


def main(argv: Optional[List[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)

    target_db = Path(args.db)
    refusal = refusal_reason_for_db_path(target_db)
    if refusal:
        print(f"[REFUSED] {refusal}", file=sys.stderr)
        return 2

    if args.validate_replay is not None:
        # Validate mode returns here, before --source is even resolved: it
        # never discovers, reads or imports a transcript.
        return run_validate_replay(target_db, args.validate_replay)

    source_dir = Path(args.source).expanduser() if args.source else (Path.home() / ".claude" / "projects")
    if not source_dir.is_dir():
        # A source that is not there is not a folder with nothing to
        # import: a mistyped path must not end like a run that succeeded.
        # Said before the store is opened, so none is created for it.
        what = "is not a directory" if source_dir.exists() else "does not exist"
        print(
            f"[CANNOT IMPORT] the source {source_dir} {what}. No transcript was read, "
            "the store was not opened and nothing was imported.",
            file=sys.stderr,
        )
        return 2
    if not os.access(source_dir, os.R_OK | os.X_OK):
        # pathlib's recursive glob silently looks like an empty directory
        # when the root cannot be listed. Refuse that false success before
        # the store is opened or a report is written.
        print(
            f"[CANNOT IMPORT] the source {source_dir} cannot be read. No transcript was read, "
            "the store was not opened and nothing was imported.",
            file=sys.stderr,
        )
        return 2
    # Canonicalize up front (absolute vs relative --source of the same
    # directory must be the same run, not two) — discover_transcripts
    # also resolves each individual file for defense in depth, but
    # resolving the root here keeps main()'s own reported source_dir
    # and the discovery root consistent.
    source_dir = source_dir.resolve()
    import_run_id = args.import_run_id or default_import_run_id()

    # Apply --limit while dispatching rather than while discovering: a
    # sub-agent transcript skipped by policy is reported, but must not use
    # one of the N import slots.
    transcript_files = discover_transcripts(source_dir)
    titles = titles_of(source_dir)

    try:
        db = open_store(target_db.expanduser())
    except sqlite3.Error as exc:
        # A --db that exists and is not a SQLite database (a text file, a
        # directory): the run did not start. One line, the type name only,
        # never a traceback. SQLite does not write to what it cannot read
        # as a database: the target is as it was.
        print(
            f"[CANNOT IMPORT] {target_db} could not be opened as a Hermes state database "
            f"({type(exc).__name__}). It was not modified and nothing was imported.",
            file=sys.stderr,
        )
        return 2
    try:
        results: List[Dict[str, Any]] = []
        limited_transcripts_seen = 0
        for path in transcript_files:
            skipped_subagent = is_subagent_transcript(path, source_dir) and not args.include_subagents
            if not skipped_subagent and args.limit is not None and limited_transcripts_seen >= args.limit:
                break
            try:
                if skipped_subagent:
                    # From the path alone: the file is not opened.
                    result = skip_one_subagent_transcript(path)
                else:
                    limited_transcripts_seen += 1
                    result = import_one_transcript(
                        db, path, import_run_id, titles.get(f"{path.parent.name}/{path.name}")
                    )
            except Exception as exc:  # noqa: BLE001 - one bad file must not abort the run
                # Content-safe by construction: NEVER interpolate str(exc)
                # into a log line, stdout, or the JSON report. Exception
                # messages can embed raw field values from the record being
                # processed (e.g. datetime.fromisoformat's ValueError
                # includes the literal malformed string it choked on) —
                # that string could be arbitrary transcript content. Only
                # the exception's TYPE NAME and the file path are ever
                # surfaced; no traceback is logged anywhere (a traceback's
                # final line also contains str(exc)).
                exc_type_name = type(exc).__name__
                logger.error(
                    "Failed to import %s: %s (no further detail logged — "
                    "see the type name only, exception content may embed "
                    "transcript data)",
                    path, exc_type_name,
                )
                result = {
                    "path": str(path),
                    "status": "error",
                    "error_type": exc_type_name,
                }
                if isinstance(exc, NoConvertibleConversationRecord):
                    # The counts every entry of a file that was read
                    # carries, ``conversion_errors`` among them: by record
                    # type, never what a record holds.
                    result.update(exc.counts)
            results.append(result)
        # After the last transcript, and only when the store changed.
        if any(r.get("status") == "imported" for r in results):
            _run_store_maintenance(db)
    finally:
        db.close()

    summary = summarize_results(
        results, import_run_id=import_run_id, source_dir=str(source_dir), db_path=str(target_db)
    )

    output = json.dumps(summary, indent=2)
    if args.dry_run_report:
        Path(args.dry_run_report).write_text(output + "\n", encoding="utf-8")
    print(output)
    if summary["files_changed_since_import"]:
        # Not an error, and the exit code does not change: the store holds
        # what it held. But the operator is told, outside the report too.
        print(
            f"[CHANGED SINCE IMPORT] {summary['files_changed_since_import']} transcript(s) already "
            "in the store have changed since their import (the size of the file differs) and were "
            "skipped as they are: a fresh import into a new copy of state.db brings them up to date.",
            file=sys.stderr,
        )
    # The report first, then the truth in the exit code: 0 only when every
    # transcript was imported, was already there, or was skipped by rule.
    return 1 if summary["files_errored"] else 0


if __name__ == "__main__":
    sys.exit(main())
