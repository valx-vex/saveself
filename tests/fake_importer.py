"""A stand-in for the real importer, with the same command line and report shape.

Used by the tests so the safety procedure can be checked without a Hermes
install. Like the real one (lot I), it leaves subagent transcripts out unless
--include-subagents, never makes a session of a workflow journal, and skips a
transcript already imported. Behaviour switches: FAKE_IMPORT_ERROR=1 (one file
errors), FAKE_REPLAY_FAIL=1 (every replay check finds a violation),
FAKE_TOUCH_LIVE=<path> (writes to that database during the import),
FAKE_CHANGED=1 (an already imported transcript is reported as changed since).
"""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--db", required=True)
p.add_argument("--source")
p.add_argument("--limit", type=int)
p.add_argument("--dry-run-report")
p.add_argument("--validate-replay")
p.add_argument("--include-subagents", action="store_true")
a = p.parse_args()

if a.validate_replay:
    if not Path(a.db).exists() or os.environ.get("FAKE_REPLAY_CANNOT"):
        sys.exit(2)
    sys.exit(3 if os.environ.get("FAKE_REPLAY_FAIL") else 0)

conn = sqlite3.connect(a.db)
conn.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, title TEXT)")
files = sorted(Path(a.source).glob("**/*.jsonl"))[: a.limit or None]
results = []
for i, f in enumerate(files):
    parts = f.relative_to(a.source).parts
    # As the real one after its lot J: without the flag, a file under a subagents
    # folder is left out on its path alone (a journal there too), never opened.
    if "subagents" in parts and not a.include_subagents:
        results.append({"path": str(f), "status": "skipped_subagent"})
        continue
    if parts[-1] == "journal.jsonl":
        results.append({"path": str(f), "status": "skipped_no_conversation"})
        continue
    if os.environ.get("FAKE_IMPORT_ERROR") and i == 0:
        results.append({"path": str(f), "status": "error", "error_type": "ValueError"})
        continue
    if os.environ.get("FAKE_TOO_LONG") and i == 0:
        results.append({"path": str(f), "status": "skipped_too_long", "messages_in_it": 12000})
        continue
    sid = f"imported_{f.stem}"
    if conn.execute("SELECT 1 FROM sessions WHERE id = ?", (sid,)).fetchone():
        status = "skipped_already_imported_changed" if os.environ.get("FAKE_CHANGED") else "skipped_already_imported"
        results.append({"path": str(f), "status": status, "hermes_session_id": sid})
        continue
    conn.execute("INSERT INTO sessions VALUES (?, ?)", (sid, f"[CC] {f.stem}"))
    results.append({"path": str(f), "status": "imported", "hermes_session_id": sid,
                    "title": f"[CC] {f.stem}", "messages_inserted": 3})
if os.environ.get("FAKE_DROP_NATIVE"):
    conn.execute("DELETE FROM sessions WHERE id = 'native_1'")
if os.environ.get("FAKE_UNKNOWN_STATUS") and results:
    results[-1]["status"] = "imported_partial"
conn.commit()
conn.close()
if os.environ.get("FAKE_TOUCH_LIVE"):
    live = sqlite3.connect(os.environ["FAKE_TOUCH_LIVE"])
    live.execute("CREATE TABLE IF NOT EXISTS woke (x)")
    live.execute("INSERT INTO woke VALUES (1)")
    live.commit()
    live.close()
summary = {"files": results, "messages_inserted_total": 3 * len([r for r in results if r["status"] == "imported"]),
           "sessions_skipped_already_imported": len([r for r in results if r["status"].startswith("skipped_already")]),
           # The real one counts compaction boundaries since 0.1.1. FAKE_BOUNDARIES="counted,not_counted".
           "boundaries_counted_total": int(os.environ.get("FAKE_BOUNDARIES", "0,0").split(",")[0]),
           "boundaries_not_counted_total": int(os.environ.get("FAKE_BOUNDARIES", "0,0").split(",")[1])}
if a.dry_run_report:
    Path(a.dry_run_report).write_text(json.dumps(summary))
print(json.dumps(summary))
# Like the real one: the report first, then exit 1 when any transcript failed.
sys.exit(1 if any(r["status"] == "error" for r in results) else 0)
