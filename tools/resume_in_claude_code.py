"""Does Claude Code really pick a conversation up again? Ask it, with a pretend model, and read what it sends.

Usage: resume_in_claude_code.py <claude command> <claude home> <project folder> <session id> <the transcript it came from>

The model is this script, on 127.0.0.1: no account, no network, no cost. Prints counts and a verdict, never a word.
"""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from saveself_core import transcripts  # noqa: E402

SEEN = []


class Model(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        if "count_tokens" in self.path:
            return self._send("application/json", json.dumps({"input_tokens": 10}))
        SEEN.append(body)
        message = {"id": "msg_pretend", "type": "message", "role": "assistant", "model": body.get("model"), "content": [],
                   "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
        if not body.get("stream"):
            return self._send("application/json", json.dumps(dict(message, content=[{"type": "text", "text": "ok"}], stop_reason="end_turn")))
        events = [("message_start", {"message": message}),
                  ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
                  ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": "ok"}}),
                  ("content_block_stop", {"index": 0}),
                  ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 1}}),
                  ("message_stop", {})]
        self._send("text/event-stream", "".join(f"event: {n}\ndata: {json.dumps(dict(d, type=n))}\n\n" for n, d in events))

    def do_GET(self):
        self._send("application/json", "{}")

    def _send(self, kind, text):
        data = text.encode()
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def words(messages):
    """Everything said in a request, by side, as one text each."""
    said = {"user": "", "assistant": "", "system": ""}
    for m in messages:
        content = m.get("content")
        for b in [{"type": "text", "text": content}] if isinstance(content, str) else content or []:
            if b.get("type") == "text":
                said[m.get("role") if m.get("role") in said else "system"] += "\n" + b.get("text", "")
    return said


def main(claude, home, project, session, origin):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as nobody:
        env = {"PATH": os.environ["PATH"], "HOME": nobody, "CLAUDE_CONFIG_DIR": home, "ANTHROPIC_API_KEY": "pretend",
               "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_address[1]}", "DISABLE_AUTOUPDATER": "1",
               "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "TERM": "dumb"}
        run = subprocess.run([claude, "--resume", session, "-p", "SAVESELF asks one more thing"], cwd=project, env=env,
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    asked = [b for b in SEEN if "SAVESELF asks one more thing" in json.dumps(b.get("messages", []))]
    if run.returncode or not asked:
        print(f"FAILED: exit {run.returncode}, requests {len(SEEN)}; {run.stderr.strip()[:300]}")
        return 1
    sent = words(max(asked, key=lambda b: len(b["messages"]))["messages"])
    expected = [x for x in transcripts.turns(Path(origin)) if x["who"] in ("user", "assistant") and x["text"].strip()]
    missing = [i for i, x in enumerate(expected, start=1) if x["text"].strip() not in sent[x["who"]]]
    print(f"messages said in the original: {len(expected)}; not found in what Claude Code sent back to the model: {len(missing)}"
          + (f" (numbers {missing[:10]})" if missing else ""))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:6]))
