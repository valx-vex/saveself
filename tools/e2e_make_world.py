"""Build a throwaway Hermes world: a native session in state.db, and two synthetic Claude Code transcripts."""
import json, sys
from pathlib import Path
home, cc = Path(sys.argv[1]), Path(sys.argv[2])
from hermes_state import SessionDB
db = SessionDB(db_path=home / "state.db")
db.create_session("native_session_1", source="cli")
db.append_message("native_session_1", "user", "SYNTH native question")
db.append_message("native_session_1", "assistant", "SYNTH native answer")
db.close()
def rec(t, uuid, ts, msg, sid):
    return {"type": t, "uuid": uuid, "parentUuid": None, "timestamp": ts, "sessionId": sid,
            "isSidechain": False, "cwd": "/tmp/synthetic", "message": msg}
for n, sid in enumerate(["11111111-2222-3333-4444-555555555555", "66666666-7777-8888-9999-000000000000"]):
    d = cc / "-tmp-synthetic-demo"
    d.mkdir(parents=True, exist_ok=True)
    day = f"2026-10-0{n+1}"
    recs = [
        rec("user", f"u1{n}", f"{day}T10:00:00.000Z", {"role": "user", "content": "SYNTH question one"}, sid),
        rec("assistant", f"a1{n}", f"{day}T10:00:05.000Z", {"role": "assistant", "model": "synthetic", "content": [
            {"type": "thinking", "thinking": "SYNTH thought", "signature": "sig"},
            {"type": "tool_use", "id": f"toolu_synth_{n}", "name": "Bash", "input": {"command": "echo hi"}}]}, sid),
        rec("user", f"u2{n}", f"{day}T10:00:06.000Z", {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"toolu_synth_{n}", "content": "hi"}]}, sid),
        rec("assistant", f"a2{n}", f"{day}T10:00:07.000Z", {"role": "assistant", "model": "synthetic", "content": [
            {"type": "text", "text": "SYNTH answer"}]}, sid),
    ]
    (d / f"{sid}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
# A third transcript with what a real Claude Code session carries besides the conversation:
# a compaction, a turn split over several records, hook output, reminders, queue operations.
sid3 = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
d = cc / "-tmp-synthetic-demo"
def r(t, uuid, ts, msg=None, **extra):
    out = {"type": t, "uuid": uuid, "parentUuid": None, "timestamp": f"2026-10-03T10:{ts}.000Z",
           "sessionId": sid3, "isSidechain": False, "cwd": "/tmp/synthetic", **extra}
    if msg is not None:
        out["message"] = msg
    return out
recs3 = [
    r("user", "h1", "00:00", {"role": "user", "content": "SYNTH old question"}),
    r("assistant", "h2", "00:05", {"role": "assistant", "id": "msg_old", "model": "synthetic",
                                   "content": [{"type": "text", "text": "SYNTH old answer"}]}),
    r("system", "h3", "01:00", subtype="compact_boundary", content="Conversation compacted",
      compactMetadata={"trigger": "auto", "preTokens": 1000}),
    r("user", "h4", "01:01", {"role": "user", "content": "SYNTH summary of the earlier part"}, isCompactSummary=True),
    r("attachment", "h5", "01:02", attachment={"type": "total_tokens_reminder", "text": "SYNTH reminder"}),
    r("user", "h6", "02:00", {"role": "user", "content": "SYNTH new question"}),
    r("assistant", "h7", "02:05", {"role": "assistant", "id": "msg_new", "model": "synthetic",
                                   "content": [{"type": "thinking", "thinking": "SYNTH thought", "signature": "s"}]}),
    r("assistant", "h8", "02:06", {"role": "assistant", "id": "msg_new", "model": "synthetic",
                                   "content": [{"type": "tool_use", "id": "toolu_h1", "name": "Bash", "input": {"command": "ls"}}]}),
    r("user", "h9", "02:07", {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_h1", "content": "SYNTH listing"}]}),
    r("attachment", "h10", "02:08", attachment={"type": "hook_output", "hookName": "PostToolUse:Bash", "toolUseID": "toolu_h1",
                                               "hookEvent": "PostToolUse", "stdout": "", "stderr": "", "exitCode": 0}),
    r("assistant", "h11", "02:09", {"role": "assistant", "id": "msg_final", "model": "synthetic",
                                    "content": [{"type": "text", "text": "SYNTH final answer"}]}),
    r("system", "h12", "02:10", subtype="turn_duration", durationMs=1234),
    {"type": "queue-operation", "operation": "enqueue", "timestamp": "2026-10-03T10:02:11.000Z", "sessionId": sid3, "content": "SYNTH queued"},
]
(d / f"{sid3}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in recs3), encoding="utf-8")

# A fourth transcript with the orders a real folder carries and a strict provider refuses:
# two calls in one turn with a user record (a skill's body) between their results, and,
# at the end, a call that never got its result (the session was cut there).
sid4 = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
def r4(t, uuid, ts, msg, **extra):
    return {"type": t, "uuid": uuid, "parentUuid": None, "timestamp": f"2026-10-04T10:{ts}.000Z",
            "sessionId": sid4, "isSidechain": False, "cwd": "/tmp/synthetic", "message": msg, **extra}
recs4 = [
    r4("user", "s1", "00:00", {"role": "user", "content": "SYNTH use the skill and list files"}),
    r4("assistant", "s2", "00:05", {"role": "assistant", "id": "msg_s", "model": "synthetic",
                                    "content": [{"type": "tool_use", "id": "toolu_skill", "name": "Skill", "input": {"skill": "synth"}}]}),
    r4("assistant", "s3", "00:06", {"role": "assistant", "id": "msg_s", "model": "synthetic",
                                    "content": [{"type": "tool_use", "id": "toolu_ls", "name": "Bash", "input": {"command": "ls"}}]}),
    r4("user", "s4", "00:07", {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_skill", "content": "SYNTH launching skill"}]}),
    r4("user", "s5", "00:08", {"role": "user", "content": [{"type": "text", "text": "SYNTH skill body"}]},
       isMeta=True, sourceToolUseID="toolu_skill"),
    r4("user", "s6", "00:09", {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_ls", "content": "SYNTH listing"}]}),
    r4("assistant", "s7", "00:10", {"role": "assistant", "id": "msg_t", "model": "synthetic",
                                    "content": [{"type": "text", "text": "SYNTH done"}]}),
    r4("user", "s8", "01:00", {"role": "user", "content": "SYNTH one more"}),
    r4("assistant", "s9", "01:05", {"role": "assistant", "id": "msg_u", "model": "synthetic",
                                    "content": [{"type": "tool_use", "id": "toolu_cut", "name": "Bash", "input": {"command": "sleep 1"}}]}),
]
(d / f"{sid4}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in recs4), encoding="utf-8")

# A fifth transcript, compacted by hand under a compaction mod that rebuilds the summary
# without Claude Code's flag (its first line is the mod's header). Claude Code writes the
# last kept answer again after the summary with its old date, and the /compact records,
# dated before the boundary, after it: the replay must still start with the summary.
sid6 = "cccccccc-dddd-eeee-ffff-000000000000"
def r6(t, uuid, ts, msg=None, **extra):
    out = {"type": t, "uuid": uuid, "parentUuid": None, "timestamp": f"2026-10-05T10:{ts}Z",
           "sessionId": sid6, "isSidechain": False, "cwd": "/tmp/synthetic", **extra}
    if msg is not None:
        out["message"] = msg
    return out
recs6 = [
    r6("user", "m1", "00:02.489", {"role": "user", "content": "SYNTH the word of the day is groovy"}),
    r6("assistant", "m2", "00:03.694", {"role": "assistant", "id": "msg_kept", "model": "synthetic",
                                        "content": [{"type": "text", "text": "SYNTH noted, groovy"}]}),
    r6("system", "m3", "00:13.440", subtype="compact_boundary", content="Conversation compacted",
       compactMetadata={"trigger": "manual", "preTokens": 1000}),
    r6("user", "m4", "00:13.467", {"role": "user", "content":
        "[Compaction \u00e0 d\u00e9couvert \u00b7 synthetic mod \u00b7 2026-10-05T10:00:13Z \u00b7 manual]\n"
        "This session is being continued from a previous conversation. SYNTH summary: the word is groovy."}),
    r6("assistant", "m5", "00:03.694", {"role": "assistant", "id": "msg_kept", "model": "synthetic",
                                        "content": [{"type": "text", "text": "SYNTH noted, groovy"}]}),
    r6("user", "m6", "00:06.213", {"role": "user", "content": "<local-command-caveat>SYNTH caveat</local-command-caveat>"}, isMeta=True),
    r6("user", "m7", "00:06.213", {"role": "user", "content": "<command-name>/compact</command-name>"}),
    r6("user", "m8", "00:13.572", {"role": "user", "content": "<local-command-stdout>SYNTH compacted</local-command-stdout>"}),
    r6("user", "m9", "00:15.043", {"role": "user", "content": "SYNTH what was the word?"}),
    r6("assistant", "m10", "00:16.765", {"role": "assistant", "id": "msg_new", "model": "synthetic",
                                         "content": [{"type": "text", "text": "SYNTH groovy"}]}),
]
(d / f"{sid6}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in recs6), encoding="utf-8")

# What Claude Code keeps beside a conversation: a subagent transcript, and a workflow
# journal (a run log, not a conversation).
sub = d / sid3 / "subagents"
(sub / "workflows" / "wf_synth").mkdir(parents=True, exist_ok=True)
recs5 = [
    {**r("user", "g1", "03:00", {"role": "user", "content": "SYNTH subagent task"}), "isSidechain": True, "agentId": "synth1"},
    {**r("assistant", "g2", "03:05", {"role": "assistant", "id": "msg_g", "model": "synthetic",
                                      "content": [{"type": "text", "text": "SYNTH subagent report"}]}), "isSidechain": True, "agentId": "synth1"},
]
(sub / "agent-synth1.jsonl").write_text("".join(json.dumps(x) + "\n" for x in recs5), encoding="utf-8")
journal = [{"type": "launched"},
           {"type": "started", "agentId": "synth2", "key": "k1", "label": "SYNTH", "phase": "SYNTH"},
           {"type": "result", "agentId": "synth2", "key": "k1", "result": "SYNTH"}]
(sub / "workflows" / "wf_synth" / "journal.jsonl").write_text("".join(json.dumps(x) + "\n" for x in journal), encoding="utf-8")
print("world ready: 7 files (5 conversations, 1 subagent, 1 workflow journal)")
