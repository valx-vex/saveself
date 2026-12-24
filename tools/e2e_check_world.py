"""After the swap: can a fresh Hermes process open the store and resume each imported session?"""
import json, sqlite3, sys
from pathlib import Path
home = Path(sys.argv[1])
from hermes_state import SessionDB
db = SessionDB(db_path=home / "state.db")
rows = db.list_sessions_rich(limit=50, include_archived=True)
print("sessions:", sorted((r["id"], r.get("source"), r.get("archived")) for r in rows))
for r in rows:
    if r.get("source") == "claude_code_import":
        if hasattr(db, "get_resume_conversations"):  # Hermes 0.23+
            model_hist, disp = db.get_resume_conversations(r["id"])
        else:  # an older Hermes (0.18): the active rows, as the gateway restores them
            model_hist = db.get_messages_as_conversation(r["id"])
        safe = db.assert_resume_safe(r["id"]) if hasattr(db, "assert_resume_safe") else "n/a (older Hermes)"
        print("resume", r["id"], "model msgs", len(model_hist), "| assert_resume_safe", safe,
              "| roles", [m.get("role") for m in model_hist])
db.close()
c = sqlite3.connect(home / "state.db")
cols = {r[1] for r in c.execute("PRAGMA table_info(messages)")}
if {"active", "compacted"} <= cols:
    for (sid,) in c.execute("SELECT id FROM sessions WHERE source='claude_code_import' ORDER BY id"):
        a = c.execute("SELECT COUNT(*) FROM messages WHERE session_id=? AND active=1", (sid,)).fetchone()[0]
        comp = c.execute("SELECT COUNT(*) FROM messages WHERE session_id=? AND active=0 AND compacted=1", (sid,)).fetchone()[0]
        inact = c.execute("SELECT COUNT(*) FROM messages WHERE session_id=? AND active=0 AND compacted=0", (sid,)).fetchone()[0]
        sysact = c.execute("SELECT COUNT(*) FROM messages WHERE session_id=? AND active=1 AND role='system'", (sid,)).fetchone()[0]
        print("rows", sid, "active", a, "compacted", comp, "harness_inactive", inact, "active_system", sysact)
        first = c.execute("SELECT substr(content, 1, 24) FROM messages WHERE session_id=? AND active=1 ORDER BY id LIMIT 1", (sid,)).fetchone()
        print("first", sid, repr(first[0] if first else None))
print("integrity:", c.execute("PRAGMA integrity_check").fetchone()[0])
print("state_meta keys:", sorted(k for (k,) in c.execute("SELECT key FROM state_meta")) if c.execute("SELECT name FROM sqlite_master WHERE name='state_meta'").fetchone() else "none")
