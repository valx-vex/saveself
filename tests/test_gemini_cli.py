import json

from saveself_core import cli, gemini_cli


def call(cid, **answer):
    return {"id": cid, "name": "read_file", "args": {"path": "x"}, "status": "success",
            "result": [{"functionResponse": {"id": cid, "name": "read_file", "response": answer}}]}


MESSAGES = [
    {"id": "u1", "type": "user", "timestamp": "2026-01-02T10:00:00.000Z",
     "content": [{"text": "  look at @x\n"}, {"text": "SECRET_file_body"}], "displayContent": [{"text": "  look at @x\n"}]},
    {"id": "i1", "type": "info", "timestamp": "2026-01-02T10:00:01.000Z", "content": "switched model"},
    {"id": "g1", "type": "gemini", "timestamp": "2026-01-02T10:00:02.000Z", "content": "reading", "model": "gemini-x",
     "thoughts": [{"subject": "s"}], "toolCalls": [call("t1", output="body"), call("t2", error="nope")]},
    {"id": "g2", "type": "gemini", "timestamp": "2026-01-02T10:00:03.000Z", "content": "done"},
]


def shape(out, sid):
    rows = [json.loads(x) for x in (out / "-gemini-cli" / f"{sid}.jsonl").read_text(encoding="utf-8").splitlines()]
    return [(r["type"], r["message"]["content"] if isinstance(r["message"]["content"], str)
             else [b["type"] for b in r["message"]["content"]]) for r in rows]


def test_the_old_form_words_tools_and_what_is_set_aside(tmp_path):
    folder = tmp_path / "tmp" / "hash" / "chats"
    folder.mkdir(parents=True)
    (folder / "session-1.json").write_text(json.dumps({"sessionId": "s-1", "messages": MESSAGES}), encoding="utf-8")
    summary = gemini_cli.write_export(tmp_path / "tmp", tmp_path / "out")
    assert shape(tmp_path / "out", "s-1") == [("user", "  look at @x\n"), ("assistant", ["text", "tool_use", "tool_use"]),
                                               ("user", ["tool_result", "tool_result"]), ("assistant", ["text"])]
    assert summary["left_out"] == {"info": 1, "thoughts": 1} and summary["kept_aside"] == 1
    aside = (tmp_path / "out" / "outside-the-thread" / "s-1.json").read_text(encoding="utf-8")
    assert "SECRET_file_body" in aside


def test_the_log_form_with_updates_and_a_rewind(tmp_path, capsys):
    rows = [{"sessionId": "s-2", "startTime": "2026-01-02T10:00:00.000Z", "kind": "main"},
            {"id": "u1", "type": "user", "content": "first", "timestamp": "2026-01-02T10:00:00.000Z"},
            {"$set": {"lastUpdated": "2026-01-02T10:00:01.000Z"}},
            {"id": "g1", "type": "gemini", "content": "draft"},
            {"id": "g1", "type": "gemini", "content": "final"},
            {"id": "u2", "type": "user", "content": "SECRET_taken_back"},
            {"$rewindTo": "u2"}]
    path = tmp_path / "session-2.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert cli.main(["convert", "--from", "gemini-cli", str(path), "--out", str(tmp_path / "out")]) == 0
    assert shape(tmp_path / "out", "s-2") == [("user", "first"), ("assistant", ["text"])]
    assert "final" in (tmp_path / "out" / "-gemini-cli" / "s-2.jsonl").read_text(encoding="utf-8")
    printed = capsys.readouterr().out
    assert "rewound 1" in printed and "SECRET_" not in printed and "first" not in printed
