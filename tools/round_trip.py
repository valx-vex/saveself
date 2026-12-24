"""The round trip through a real Hermes: exports, transcripts, Hermes, transcripts again. Every message is compared.

Usage: round_trip.py <the Python of a Hermes> [<folder with hermes_state.py, when that Python does not know it>]

Everything is invented (tools/make_exports.py) and lives in a throwaway folder. Exits 0 when nothing differs.
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import make_exports  # noqa: E402
from saveself_core import chatgpt, convert_claude_ai, leave, proof, transcripts  # noqa: E402

NATIVE = """
import sys
from pathlib import Path
from hermes_state import SessionDB
db = SessionDB(Path(sys.argv[1]))
s = "20261224_100000_native"
db.create_session(session_id=s, source="cli", model="invented")
db.append_message(session_id=s, role="user", content="  born in Hermes \\n")
db.append_message(session_id=s, role="assistant", content="and it leaves too", reasoning="hm",
                  tool_calls=[{"id": "call_1", "type": "function", "function": {"name": "terminal", "arguments": '{"cmd": "ls"}'}}])
db.append_message(session_id=s, role="tool", content="a.txt", tool_call_id="call_1", tool_name="terminal")
"""


def main(python, hermes_code=None):
    with tempfile.TemporaryDirectory(prefix="saveself-round-trip-") as world:
        world = Path(world)
        env = dict(os.environ, HERMES_HOME=str(world / "hermes"), PYTHONDONTWRITEBYTECODE="1", HOME=str(world))
        if hermes_code:
            env["PYTHONPATH"] = str(Path(hermes_code).resolve())
        (world / "hermes").mkdir()
        (world / "copy").mkdir()
        (world / "second").mkdir()
        store = world / "copy" / "state.db"
        make_exports.main(world / "exports")
        chatgpt.write_export(world / "exports" / "chatgpt.zip", world / "middle")
        convert_claude_ai.write_export(world / "exports" / "claude-ai.zip", world / "middle")
        subprocess.run([python, "-c", NATIVE, str(store)], env=env, check=True)

        def bring_in(source, into):
            run = subprocess.run([python, str(ROOT / "saveself_core" / "importer" / "valxos_saveself_import.py"), "--source", str(source),
                                  "--db", str(into)], env=env, capture_output=True, text=True)
            if run.returncode:
                sys.exit(f"the import failed (exit {run.returncode})")

        bring_in(world / "middle", store)
        # A person opens them in Hermes, which writes its own settings over our mark, then brings everything in again.
        (world / "opened").mkdir()
        again = world / "opened" / "state.db"
        for wanted in ("backup", "forget", "count"):
            with sqlite3.connect(store if wanted == "backup" else again) as db:
                if wanted == "backup":
                    copy = sqlite3.connect(again)
                    db.backup(copy)
                    copy.close()
                    before = db.execute("SELECT count(*) FROM sessions").fetchone()[0]
                elif wanted == "forget":
                    db.execute("UPDATE sessions SET model_config = '{}', source = 'cli' WHERE id GLOB 'session_*'")
                elif db.execute("SELECT count(*) FROM sessions").fetchone()[0] != before:
                    sys.exit("a conversation opened in Hermes came in twice")
            db.close()
            if wanted == "forget":
                bring_in(world / "middle", again)
        print("opened in Hermes, then brought in again: none came in twice")
        read = leave.leave("transcripts", store=store, out=world / "back")
        different = messages = 0
        for origin in transcripts.conversations(world / "middle"):
            found = proof.compare(origin, world / "back" / "-hermes" / origin.name)
            messages += len(proof.fingerprint(origin))
            different += bool(found)
            print(f"{origin.parent.name.strip('-'):10} {'the same' if not found else 'DIFFERENT: ' + '; '.join(found[:3])}")
        # and a conversation born in Hermes, out and in again, into a store that has never seen it
        subprocess.run([python, "-c", "import sys; from pathlib import Path; from hermes_state import SessionDB; SessionDB(Path(sys.argv[1]))",
                        str(world / "second" / "state.db")], env=env, check=True)
        bring_in(world / "back", world / "second" / "state.db")
        leave.leave("transcripts", store=world / "second" / "state.db", out=world / "again")
        for origin in transcripts.conversations(world / "back"):
            found = proof.compare(origin, world / "again" / "-hermes" / origin.name)
            messages += len(proof.fingerprint(origin))
            different += bool(found)
            print(f"{'second trip':10} {'the same' if not found else 'DIFFERENT: ' + '; '.join(found[:3])}")
        print(json.dumps({"read from Hermes": read["read"]["counts"], "messages compared": messages, "conversations that differ": different}))
        return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
