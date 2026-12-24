import json
import shutil
import subprocess

import pytest

from saveself_core import cli, codex, sessions

SID = "0199aaaa-1111-7222-8333-444455556666"


def rec(kind, payload, n):
    return {"timestamp": f"2026-01-02T10:00:{n:02d}.000Z", "type": kind, "payload": payload}


def message(role, *texts, mid=None, kind=None):
    block = kind or ("output_text" if role == "assistant" else "input_text")
    return {"type": "message", "id": mid, "role": role, "content": [{"type": block, "text": t} for t in texts]}


def session(tmp_path, *extra):
    lines = [rec("session_meta", {"id": SID, "base_instructions": "SECRET_base", "cwd": "/somewhere"}, 0),
             rec("response_item", message("developer", "SECRET_developer"), 1),
             rec("response_item", message("user", "<environment_context>\n<cwd>/x</cwd>\n</environment_context>"), 2),
             rec("response_item", message("user", "  my question\n", mid="u1"), 3),
             rec("event_msg", {"type": "user_message", "message": "  my question\n"}, 3),
             rec("response_item", {"type": "reasoning", "summary": [], "encrypted_content": "zz"}, 4),
             rec("response_item", {"type": "function_call", "call_id": "c1", "name": "shell", "arguments": '{"cmd": "ls"}'}, 5),
             rec("response_item", {"type": "function_call_output", "call_id": "c1", "output": "a file"}, 6),
             rec("response_item", {"type": "custom_tool_call", "call_id": "c2", "name": "apply_patch", "input": "patch"}, 7),
             rec("response_item", {"type": "custom_tool_call_output", "call_id": "c2",
                                   "output": [{"type": "input_text", "text": "done"}]}, 8),
             rec("response_item", {"type": "function_call_output", "call_id": "nobody", "output": "stray"}, 9),
             rec("response_item", message("assistant", "the answer", mid="a1"), 10), *extra]
    folder = tmp_path / "sessions" / "2026" / "01" / "02"
    folder.mkdir(parents=True)
    (folder / f"rollout-2026-01-02T10-00-00-{SID}.jsonl").write_text(
        "".join(json.dumps(x) + "\n" for x in lines) + '{"cut in the mid', encoding="utf-8")
    return tmp_path / "sessions"


def records(out):
    return [json.loads(x) for x in (out / "-codex" / f"{SID}.jsonl").read_text(encoding="utf-8").splitlines()]


def test_words_tools_and_dates_and_what_is_left_out(tmp_path):
    summary = codex.write_export(session(tmp_path), tmp_path / "out")
    got = records(tmp_path / "out")
    kinds = [(r["type"], r["message"]["content"] if isinstance(r["message"]["content"], str)
              else r["message"]["content"][0]["type"]) for r in got]
    assert kinds == [("user", "  my question\n"), ("assistant", "tool_use"), ("user", "tool_result"),
                     ("assistant", "tool_use"), ("user", "tool_result"), ("assistant", "text")]
    assert got[1]["message"]["content"][0]["input"] == {"cmd": "ls"}
    assert got[3]["message"]["content"][0]["input"] == {"input": "patch"}
    assert got[0]["saveself"] == {"from": "codex", "id": "u1"} and got[0]["timestamp"] == "2026-01-02T10:00:03.000Z"
    assert summary["left_out"] == {"developer": 1, "injected_context": 1, "reasoning": 1, "stray_tool_result": 1,
                                   "unreadable_line": 1}
    assert "SECRET_" not in (tmp_path / "out" / "-codex" / f"{SID}.jsonl").read_text(encoding="utf-8")


def test_the_command_prints_counts_only_and_the_same_bytes_twice(tmp_path, capsys):
    source = session(tmp_path)
    for name in ("one", "two"):
        assert cli.main(["convert", "--from", "codex", str(source), "--out", str(tmp_path / name)]) == 0
    printed = capsys.readouterr().out
    assert "my question" not in printed and "the answer" not in printed
    one, two = ((tmp_path / n / "-codex" / f"{SID}.jsonl").read_bytes() for n in ("one", "two"))
    assert one == two
    index = json.loads((tmp_path / "one" / "outside-the-thread" / "conversations.json").read_text(encoding="utf-8"))
    assert [(e["source"], e["file"], e["messages_in_thread"]) for e in index] == [("codex", f"{SID}.jsonl", 6)]


def test_a_folder_with_no_session_says_so(tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    assert cli.main(["convert", "--from", "codex", str(tmp_path / "empty"), "--out", str(tmp_path / "out")]) == 2
    assert "cannot read" in capsys.readouterr().out and not (tmp_path / "out").exists()


def test_a_compressed_session_is_read_and_the_same_one_twice_counts_once(tmp_path):
    source = session(tmp_path)
    (plain,) = source.rglob("rollout-*.jsonl")
    tool = shutil.which("zstd")
    if not tool:
        pytest.skip("no zstd tool to write the compressed file")
    subprocess.run([tool, "-q", str(plain), "-o", str(plain) + ".zst"], check=True)
    summary = codex.write_export(source, tmp_path / "out")
    assert (summary["read"], summary["written"], summary["duplicates_skipped"]) == (2, 1, 1)
    plain.unlink()
    assert codex.write_export(source, tmp_path / "out2")["written"] == 1


def test_a_compressed_session_this_python_cannot_open_is_said(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "s"
    folder.mkdir()
    (folder / "rollout-x.jsonl.zst").write_bytes(b"zz")

    def cannot(path):
        raise sessions.CannotRead(codex.NO_ZSTD)

    monkeypatch.setattr(codex, "_open_zst", cannot)
    assert cli.main(["convert", "--from", "codex", str(folder), "--out", str(tmp_path / "out")]) == 3
    printed = capsys.readouterr().out
    assert "NOT READ: 1 session(s)" in printed and "3.14" in printed
