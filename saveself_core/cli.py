"""saveself: bring Claude Code conversations home to Hermes Agent, safely.

The live session store is never written by the importer. This command wraps
the operator procedure around it: check that Hermes is stopped, back up
state.db, import into a copy, check that every imported session can be
replayed, then swap the copy in, keeping the backup. Every check has three
outcomes, and "could not check" stops the run.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__, dbsafe, hermes, holders

IMPORTER = Path(__file__).resolve().parent / "importer" / "valxos_saveself_import.py"


def say(kind: str, text: str) -> None:
    print(f"[{kind}] {text}", flush=True)


def _common_paths(args: argparse.Namespace):
    home = Path(args.hermes_home).expanduser() if args.hermes_home else hermes.active_hermes_home()
    db = Path(args.state_db).expanduser() if args.state_db else hermes.state_db_path(home, args.profile)
    return home, db


def _require_stopped(db: Path, assume_stopped: bool) -> bool:
    held, details, method = holders.check(db)
    if held is None:
        if assume_stopped:
            say("WARN", f"could not prove that nothing holds {db} ({method}); continuing because of --assume-stopped")
            return True
        say("STOP", f"could not prove that nothing holds {db} ({method}).")
        for line in details:
            print(f"    {line}")
        print("    Quit every Hermes process (gateway, Desktop app, dashboard, cron), then rerun.")
        return False
    if held:
        say("STOP", f"{db} is in use. Quit every Hermes process (gateway, Desktop app, dashboard, cron), then rerun:")
        for line in details:
            print(f"    {line}")
        return False
    say("OK", f"nothing holds {db} ({method})")
    return True


def _source_files(src: Path):
    """The ``.jsonl`` files under *src*, sorted as the importer sees them: your
    conversations; subagent transcripts (a ``subagents`` folder between *src* and
    the file), imported only with ``--include-subagents``; and workflow journals
    (``subagents/workflows/<run>/journal.jsonl``), run logs that never become a session."""
    main, subagents, journals = [], [], []
    for f in sorted(src.rglob("*.jsonl")):
        if not f.is_file():
            continue
        parts = f.relative_to(src).parts
        if parts[-1] == "journal.jsonl" and "workflows" in parts:
            journals.append(f)
        elif "subagents" in parts[:-1]:
            subagents.append(f)
        else:
            main.append(f)
    return main, subagents, journals


def _unreadable_folders(src: Path) -> List[str]:
    """Folders under *src* (or *src* itself) that cannot be listed. A search for
    transcripts passes over them without a word, so their conversations would be
    neither counted nor imported: they are named instead."""
    unreadable: List[str] = []
    for _ in os.walk(src, onerror=lambda exc: unreadable.append(str(exc.filename))):
        pass
    return unreadable


def _unreadable_note(unreadable: List[str]) -> str:
    shown = "; ".join(unreadable[:5]) + (f"; … and {len(unreadable) - 5} more" if len(unreadable) > 5 else "")
    return (f"{len(unreadable)} folder(s) under the source could not be read, so the transcripts in them are "
            f"neither counted nor imported: {shown}")


def _size(files) -> int:
    return sum(f.stat().st_size for f in files)


def _transcript_bytes(src: Path, include_subagents: bool) -> int:
    """What will be imported, for the disk check."""
    main, subagents, _ = _source_files(src)
    return _size(main) + (_size(subagents) if include_subagents else 0)


def _describe_source(src: Path, include_subagents: bool) -> str:
    main, subagents, journals = _source_files(src)
    fate = "brought in as their own sessions" if include_subagents else "left out (add --include-subagents to bring them)"
    return (f"{len(main)} conversation(s), {_size(main) // 2**20} MB; "
            f"{len(subagents)} subagent transcript(s), {_size(subagents) // 2**20} MB, {fate}; "
            f"{len(journals)} workflow journal(s), never imported")


def cmd_doctor(args: argparse.Namespace) -> int:
    home, db = _common_paths(args)
    problems = 0
    say("OK" if home.is_dir() else "PROBLEM", f"Hermes home: {home}")
    problems += 0 if home.is_dir() else 1
    if db.exists():
        try:
            dbsafe.check_integrity(db)
            say("OK", f"session store: {db} (integrity ok)")
        except dbsafe.SafetyError as exc:
            say("PROBLEM", str(exc))
            problems += 1
        src = Path(args.source).expanduser() if args.source else None
        transcripts = _transcript_bytes(src, args.include_subagents) if src and src.is_dir() else 0
        need, free = dbsafe.room_needed(db, transcripts), dbsafe.room_free(db)
        say("OK" if free >= need else "PROBLEM", f"disk room: {free // 2**20} MB free, about {need // 2**20} MB needed")
        problems += 0 if free >= need else 1
    else:
        say("PROBLEM", f"no session store at {db} (use --state-db, or Hermes's own -p <profile>)")
        problems += 1
    python, how = hermes.hermes_python(args.hermes_python, inside_hermes=getattr(args, "inside_hermes", False))
    if python is None:
        say("CANNOT CHECK", how)
        problems += 1
    else:
        ok, detail = hermes.can_import_hermes(python, home)
        say("OK" if ok else "PROBLEM", f"{detail} ({how})")
        problems += 0 if ok else 1
    if args.source:
        src = Path(args.source).expanduser()
        unreadable = _unreadable_folders(src) if src.is_dir() else []
        if src.is_dir() and str(src) in unreadable:
            say("PROBLEM", f"Claude Code transcripts: {src} cannot be read")
            problems += 1
        else:
            say("OK" if src.is_dir() else "PROBLEM",
                f"Claude Code transcripts: {src}" + (f" ({_describe_source(src, args.include_subagents)})" if src.is_dir() else ""))
            problems += 0 if src.is_dir() else 1
            if unreadable:
                say("PROBLEM", _unreadable_note(unreadable))
                problems += 1
    if db.exists():
        held, details, method = holders.check(db)
        if held is None:
            say("CANNOT CHECK", f"whether anything holds the session store ({method})")
            problems += 1
        else:
            say("PROBLEM" if held else "OK", f"session store {'in use: ' + '; '.join(details) if held else 'not held by any process'} ({method})")
            problems += 1 if held else 0
    say("DONE", "ready" if problems == 0 else f"{problems} thing(s) to fix before an import")
    return 0 if problems == 0 else 1


def _run_importer(python: Path, home: Path, argv: List[str]) -> subprocess.CompletedProcess:
    env = dict(os.environ, HERMES_HOME=str(home))
    return subprocess.run([str(python), str(IMPORTER), *argv], capture_output=True, text=True, env=env)


KNOWN_STATUSES = {
    "imported",
    "skipped_already_imported",
    "skipped_already_imported_changed",  # imported before; the file has changed since
    "skipped_subagent",  # a subagent transcript, without --include-subagents
    "skipped_no_conversation",  # a file with no conversation in it (a workflow journal)
    "error",
}


def _undo_hint(args: argparse.Namespace, backup: Path) -> str:
    prefix = "hermes saveself" if getattr(args, "inside_hermes", False) else "saveself"
    return f"{prefix} restore --backup {backup}"


def cmd_import(args: argparse.Namespace) -> int:
    home, given = _common_paths(args)
    source = Path(args.source).expanduser()
    if not source.is_dir():
        say("STOP", f"--source {source} is not a directory")
        return 2
    unreadable = _unreadable_folders(source)
    if str(source) in unreadable:
        say("STOP", f"--source {source} cannot be read; nothing was written")
        return 2
    if not given.exists():
        say("STOP", f"no session store at {given}; start Hermes once to create it, or pass --state-db")
        return 2
    live = dbsafe.real_path(given)
    if live != given.absolute():
        say("OK", f"{given} is a link to {live}: working next to {live}, the link stays as it is")
    if any(ch in str(live) for ch in "#?%"):
        say("STOP", f"the path {live} contains #, ? or %: Hermes's own read-only check cannot name such a file "
                    "safely yet. Move the store (or pass --state-db) to a path without those characters. Nothing was written.")
        return 2
    if not IMPORTER.exists():
        say("STOP", f"the importer is missing from this install ({IMPORTER})")
        return 2
    python, how = hermes.hermes_python(args.hermes_python, inside_hermes=getattr(args, "inside_hermes", False))
    if python is None:
        say("STOP", how)
        return 2
    ok, detail = hermes.can_import_hermes(python, home)
    if not ok:
        say("STOP", detail)
        return 2
    say("OK", detail)
    if not _require_stopped(live, args.assume_stopped):
        return 2
    say("OK", f"Claude Code transcripts: {source} ({_describe_source(source, args.include_subagents)})")
    if unreadable:
        say("NOTE", _unreadable_note(unreadable))
    need, free = dbsafe.room_needed(live, _transcript_bytes(source, args.include_subagents)), dbsafe.room_free(live)
    if free < need:
        say("STOP", f"not enough free disk next to {live}: {free // 2**20} MB free, about {need // 2**20} MB needed "
                    "(a backup, a work copy and the finished copy, plus what your transcripts add). "
                    "Nothing was written.")
        return 2
    say("OK", f"disk room: {free // 2**20} MB free, about {need // 2**20} MB needed")

    tag = dbsafe.stamp()
    mode = dbsafe.file_mode(live)
    backup = live.with_name(f"{live.name}.saveself-backup-{tag}")
    # The work copy lives in a folder of its own: the engine refuses any store whose
    # folder looks like a Hermes home (config.yaml, auth.json, profiles, ...).
    work_dir = live.with_name(f"{live.name}.saveself-work-{tag}")
    work = work_dir / "state.db"
    report = live.with_name(f"{live.name}.saveself-report-{tag}.json")
    try:
        dbsafe.require_session_store(live)
        live_sha = dbsafe.sha256_file(live)
        live_mode = dbsafe.journal_mode(live)
        dbsafe.snapshot(live, backup, mode)
        say("OK", f"backup written and checked: {backup}")
        work_dir.mkdir(mode=0o700)
        dbsafe.snapshot(live, work, mode)
        say("OK", f"work copy written and checked: {work}")
    except dbsafe.SafetyError as exc:
        say("STOP", f"{exc}. The live store was not touched")
        return 2

    argv = ["--db", str(work), "--source", str(source), "--dry-run-report", str(report)]
    if args.limit:
        argv += ["--limit", str(args.limit)]
    if args.include_subagents:
        argv.append("--include-subagents")
    proc = _run_importer(python, home, argv)
    if report.exists():
        os.chmod(report, mode)
    # Exit 1 means "the report is written, and some transcript failed": read the
    # report and name the files. Any other non-zero code is the importer failing.
    if proc.returncode not in (0, 1):
        say("STOP", f"the importer exited with code {proc.returncode}; the live store was not touched")
        sys.stderr.write(proc.stderr[-2000:])
        return 2
    try:
        summary = json.loads(proc.stdout)
        files = summary["files"]
    except (json.JSONDecodeError, KeyError, TypeError):
        say("STOP", "the importer's report could not be read; the live store was not touched")
        sys.stderr.write(proc.stderr[-2000:])
        return 2
    if proc.returncode == 1 and not any(f.get("status") == "error" for f in files):
        say("STOP", "the importer said a transcript failed, but its report names none; the live store was not touched")
        return 2
    unknown = sorted({str(f.get("status")) for f in files} - KNOWN_STATUSES)
    if unknown:
        say("STOP", f"the importer reported a status this version does not know ({', '.join(unknown)}); "
                    "the live store was not touched")
        return 3
    def count(*statuses: str) -> int:
        return sum(1 for f in files if f.get("status") in statuses)

    imported = [f for f in files if f.get("status") == "imported"]
    errored = [f for f in files if f.get("status") == "error"]
    already = count("skipped_already_imported", "skipped_already_imported_changed")
    changed = count("skipped_already_imported_changed")
    left_out = count("skipped_subagent")
    say("OK", f"imported into the copy: {len(imported)} session(s), "
              f"{summary.get('messages_inserted_total', 0)} message(s); "
              f"already there: {already}" + (f" ({changed} of them changed since their import)" if changed else "")
              + f"; subagent files left out: {left_out}; no conversation in it: {count('skipped_no_conversation')}"
              + f"; errors: {len(errored)}")
    if left_out:
        say("NOTE", f"{left_out} file(s) in subagents folders were left out; add --include-subagents to bring "
                    "the subagent transcripts, each as its own archived session")
    if changed:
        say("NOTE", f"{changed} transcript(s) grew after their import (a conversation you went on with) and "
                    "were not imported again: SAVESELF does not update an imported session yet. Report: " + str(report))
    if "boundaries_counted_total" in summary or "boundaries_not_counted_total" in summary:
        counted = summary.get("boundaries_counted_total", 0)
        not_counted = summary.get("boundaries_not_counted_total", 0)
        say("OK", f"compaction boundaries: {counted} counted, {not_counted} not counted")
        if not_counted:
            say("NOTE", f"{not_counted} compaction boundary(ies) had no summary SAVESELF could recognize: "
                        "the conversation before them is replayed too, as if no compaction had happened. "
                        "Nothing is lost. Report: " + str(report))
    if errored:
        say("STOP", f"{len(errored)} transcript(s) could not be imported, so nothing is swapped; the live store was not touched.")
        for item in errored[:20]:
            print(f"    {item.get('path', '?')} ({item.get('error_type', 'unknown error')})")
        if len(errored) > 20:
            print(f"    … and {len(errored) - 20} more, in the report: {report}")
        print("    These files are never changed. To import the others, point --source at a copy of the folder "
              "without them. Report: " + str(report))
        return 3

    bad = 0
    for item in imported:
        check = _run_importer(python, home, ["--db", str(work), "--validate-replay", item["hermes_session_id"]])
        if check.returncode == 0:
            continue
        bad += 1
        kind = "cannot be replayed" if check.returncode == 3 else "could not be checked"
        say("PROBLEM", f"{item['hermes_session_id']} {kind}")
    if bad:
        say("STOP", f"{bad} imported session(s) failed the replay check; the live store was not touched")
        return 3
    say("OK", f"every imported session passed the replay check ({len(imported)})")

    try:
        lost = dbsafe.missing_rows(backup, work)
    except dbsafe.SafetyError as exc:
        say("STOP", f"{exc}. The live store was not touched")
        return 2
    if any(lost.values()):
        say("STOP", "rows that were in your store are missing from the copy ("
                    + ", ".join(f"{t}: {n}" for t, n in lost.items() if n) + "); the live store was not touched")
        return 3
    say("OK", "every row already in your store is still in the copy")

    if not imported:
        say("DONE", f"nothing new to import; the live store was not touched. Backup kept at {backup}")
        return 0
    if args.dry_run:
        say("DONE", f"dry run: nothing was swapped. The copy is kept at {work} and the backup at {backup}")
        return 0

    ready = live.with_name(f"{live.name}.saveself-ready-{tag}")
    try:
        dbsafe.finalize(work, ready, mode)
        if dbsafe.table_counts(ready, own=True) != dbsafe.table_counts(work, own=True):
            raise dbsafe.SafetyError(f"{ready} does not hold the same rows as {work}")
    except dbsafe.SafetyError as exc:
        say("STOP", f"{exc}. Nothing was swapped; the copy is kept at {work}")
        return 2
    # The last holder check sits right before the swap, after the slow steps.
    if not _require_stopped(live, args.assume_stopped):
        say("STOP", f"nothing was swapped. The finished copy is kept at {ready}")
        return 2
    try:
        parked = dbsafe.swap_in(ready, live, live_sha, f".saveself-parked-{tag}", restore_mode=live_mode)
    except dbsafe.PostSwapError as exc:
        say("WARN", f"the swap is DONE, but a check after it failed: {exc}")
        say("WARN", f"your backup: {backup}")
        say("WARN", f"to go back: {_undo_hint(args, backup)}")
        return 4
    except dbsafe.SafetyError as exc:
        say("STOP", f"{exc}. The finished copy is kept at {ready}")
        return 2
    for p in parked:
        say("OK", f"side file of the old store kept aside: {p}")
    say("OK", f"the work copy is kept for inspection: {work}")
    say("OK", f"the session store now holds your conversations: {live}")
    say("OK", f"your backup: {backup}  (undo: {_undo_hint(args, backup)})")
    print("\nResume a conversation:")
    for item in imported:
        print(f"    hermes --resume {item['hermes_session_id']}    # {item.get('title', '')}")
    print("Imported sessions are archived: they stay out of the default list and resume by id or title.")
    print("A session over 20,000 messages needs: hermes config set sessions.max_resume_messages 0")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    home, given = _common_paths(args)
    backup = Path(args.backup).expanduser()
    if not backup.is_file():
        say("STOP", f"{backup} does not exist")
        return 2
    try:
        dbsafe.check_integrity(backup)
        dbsafe.require_session_store(backup)
    except dbsafe.SafetyError as exc:
        say("STOP", f"{exc}; nothing was restored")
        return 2
    live = dbsafe.real_path(given) if given.exists() else given.absolute()
    if not _require_stopped(live, args.assume_stopped):
        return 2
    tag = dbsafe.stamp()
    mode = dbsafe.file_mode(backup)
    ready = live.with_name(f"{live.name}.saveself-restore-{tag}")
    current = live.with_name(f"{live.name}.saveself-before-restore-{tag}")
    try:
        dbsafe.finalize(backup, ready, mode)
    except dbsafe.SafetyError as exc:
        say("STOP", f"{exc}; nothing was restored")
        return 2
    # The last holder check sits right before the move, after the slow copy.
    if not _require_stopped(live, args.assume_stopped):
        say("STOP", f"nothing was restored. The prepared copy is kept at {ready}")
        return 2
    if live.exists():
        # The store as it is now is moved aside as it is, without opening it (it may
        # be the broken store you are restoring away from), with its side files.
        try:
            dbsafe.move_aside(live, current)
        except dbsafe.SafetyError as exc:
            say("STOP", f"{exc}; nothing was restored")
            return 2
        say("OK", f"the store as it was is kept aside, untouched, with its side files: {current}")
    os.replace(ready, live)
    try:
        dbsafe.check_integrity(live, own=True)
    except dbsafe.SafetyError as exc:
        say("WARN", f"restored, but the check after it failed: {exc}")
        return 4
    say("OK", f"{live} is back to {backup}")
    return 0


def add_commands(parser: argparse.ArgumentParser, *, inside_hermes: bool = False) -> None:
    """Add doctor / import / restore to *parser* (the standalone command, or `hermes saveself`)."""
    parser.set_defaults(inside_hermes=inside_hermes)
    sub = parser.add_subparsers(dest="saveself_command", metavar="{doctor,import,restore}")

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--hermes-home", help="Hermes home (default: $HERMES_HOME or ~/.hermes)")
        p.add_argument("--profile", help="Hermes profile whose store to use (profiles/<name>/state.db)")
        p.add_argument("--state-db", help="explicit path to the session store (overrides --hermes-home/--profile)")
        p.add_argument("--hermes-python", help="the Python Hermes runs on (default: read from the `hermes` command)")
        p.add_argument("--assume-stopped", action="store_true",
                       help="continue when the running-Hermes check cannot run (you checked yourself)")

    doctor = sub.add_parser("doctor", help="check everything an import needs, change nothing")
    common(doctor)
    doctor.add_argument("--source", help="your Claude Code projects folder, to check it too")
    doctor.add_argument("--include-subagents", action="store_true",
                        help="count subagent transcripts as an import with --include-subagents would")
    doctor.set_defaults(func=cmd_doctor)

    imp = sub.add_parser("import", help="import Claude Code conversations into Hermes, safely")
    common(imp)
    imp.add_argument("--source", required=True,
                     help="your Claude Code projects folder, read only (usually ~/.claude/projects)")
    imp.add_argument("--dry-run", action="store_true", help="do everything except the final swap")
    imp.add_argument("--limit", type=int, help="import only the first N transcripts (subagent files left out do not count)")
    imp.add_argument("--include-subagents", action="store_true",
                     help="also import subagent transcripts, each as its own archived session (left out by default)")
    imp.set_defaults(func=cmd_import)

    restore = sub.add_parser("restore", help="put a backup back in place")
    common(restore)
    restore.add_argument("--backup", required=True, help="a state.db.saveself-backup-* file")
    restore.set_defaults(func=cmd_restore)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="saveself", description=__doc__.splitlines()[0])
    parser.add_argument("--version", action="version", version=f"saveself {__version__}")
    add_commands(parser)
    return parser


def dispatch(args: argparse.Namespace) -> int:
    if not getattr(args, "func", None) or not getattr(args, "saveself_command", None):
        say("HELP", "use one of: doctor, import, restore (add --help to any of them)")
        return 2
    return args.func(args)


def main(argv: Optional[List[str]] = None) -> int:
    return dispatch(build_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
