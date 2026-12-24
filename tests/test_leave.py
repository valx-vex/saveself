import json
import os
import re
import sqlite3
import stat
import sys
from pathlib import Path

import pytest

from saveself_core import chatgpt, cli, convert_claude_ai, from_hermes, leave, proof, transcripts
from saveself_core.folder import PlainError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import make_exports  # noqa: E402

SCHEMA = """
CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, model TEXT, model_config TEXT, title TEXT, started_at REAL,
                       ended_at REAL, parent_session_id TEXT);
CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, tool_call_id TEXT,
                       tool_calls TEXT, tool_name TEXT, timestamp REAL, reasoning TEXT, reasoning_content TEXT,
                       active INTEGER DEFAULT 1, compacted INTEGER DEFAULT 0);
"""


@pytest.fixture
def middle(tmp_path):
    make_exports.main(tmp_path / "exports")
    out = tmp_path / "middle"
    chatgpt.write_export(tmp_path / "exports" / "chatgpt.zip", out)
    convert_claude_ai.write_export(tmp_path / "exports" / "claude-ai.zip", out)
    return out


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "hermes" / "state.db"
    path.parent.mkdir()
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)

    def session(sid, rows, title="A title", source="cli", config=None):
        conn.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?)", (sid, source, "glm", json.dumps(config) if config else None, title, 1.0, 2.0, None))
        for n, row in enumerate(rows):
            row = {"timestamp": 1_750_000_000.25 + n, "active": 1, "compacted": 0, **row}
            keys = list(row)
            conn.execute(f"INSERT INTO messages (session_id, {', '.join(keys)}) VALUES (?{', ?' * len(keys)})", [sid] + [row[k] for k in keys])
        conn.commit()
    yield path, session
    conn.close()


def read(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]


def to_claude(middle, tmp_path):
    return leave.leave("claude-code", source=middle, claude_home=tmp_path / "claude", project=tmp_path / "my talks")


# ── to Claude Code ─────────────────────────────────────────────────────────

def test_every_word_reaches_claude_code_and_the_proof_says_so(middle, tmp_path):
    result = to_claude(middle, tmp_path)
    assert (result["found"], result["written"], result["different"]) == (4, 4, 0)
    assert result["messages checked"] == sum(len(proof.fingerprint(p)) for p in transcripts.conversations(middle)) > 35
    written = sorted(Path(result["folder"]).glob("*.jsonl"))
    assert len(written) == 4
    for path in written:
        for record in read(path):
            assert record["sessionId"] == path.stem
            assert record.get("cwd", result["project"]) == result["project"]
    titles = {r["customTitle"] for p in written for r in read(p) if r["type"] == "custom-title"}
    assert "Invented <0> & co" in titles


def test_the_folder_is_the_one_claude_code_looks_in(middle, tmp_path):
    result = to_claude(middle, tmp_path)
    assert Path(result["folder"]).name == re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(tmp_path / "my talks"))
    assert stat.S_IMODE(Path(result["folder"]).stat().st_mode) == 0o700
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in Path(result["folder"]).iterdir())


def test_twice_changes_nothing_and_a_conversation_that_went_on_is_left_alone(middle, tmp_path):
    first = to_claude(middle, tmp_path)
    files = {p.name: p.read_bytes() for p in Path(first["folder"]).iterdir()}
    again = to_claude(middle, tmp_path)
    assert (again["written"], again["already there"]) == (0, 4)
    assert again["sessions"] == first["sessions"]  # a second time, every one still has its line
    grown = Path(first["folder"]) / f"{first['sessions'][0]['session']}.jsonl"
    with open(grown, "a") as handle:
        handle.write('{"type": "user", "message": {"role": "user", "content": "one more"}}\n')
    after = grown.read_bytes()
    third = to_claude(middle, tmp_path)
    assert (third["already there"], third["left alone, a different one is there"]) == (3, 1)
    assert third["sessions"] == first["sessions"]  # the one that went on is the one they would look for
    assert grown.read_bytes() == after and len(files) == 4


def test_an_id_that_is_not_a_uuid_gets_one_always_the_same(tmp_path):
    folder = tmp_path / "in" / "-hermes"
    folder.mkdir(parents=True)
    (folder / "20261224_a.jsonl").write_text('{"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"role": "user", "content": "hi"}}\n')
    made = [leave.to_claude_code(tmp_path / "in", tmp_path / home, tmp_path / "p")["sessions"][0]["session"] for home in ("a", "b")]
    assert made[0] == made[1] and re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", made[0])


def test_the_programs_own_records_and_the_accounts_in_them_stay_behind(tmp_path):
    folder = tmp_path / "in" / "-x"
    folder.mkdir(parents=True)
    (folder / "a.jsonl").write_text("\n".join(json.dumps(r) for r in (
        {"type": "session-owner", "accountUuid": "ACCOUNT"}, {"type": "bridge-session", "ownerAccountUuid": "ACCOUNT"},
        {"type": "user", "timestamp": "2026-01-01T00:00:00Z", "gitBranch": "BRANCH", "message": {"role": "user", "content": "hi"}})) + "\n")
    result = leave.to_claude_code(tmp_path / "in", tmp_path / "claude", tmp_path / "p")
    text = next(Path(result["folder"]).iterdir()).read_text()
    assert "ACCOUNT" not in text and "BRANCH" not in text
    assert result["left out"] == {"records of the program itself, not carried": 2}


def test_its_own_project_is_refused(middle, tmp_path):
    result = to_claude(middle, tmp_path)
    with pytest.raises(PlainError, match="already are"):
        leave.to_claude_code(Path(result["folder"]), tmp_path / "claude", tmp_path / "my talks")


# ── to files ───────────────────────────────────────────────────────────────

def test_files_hold_every_word_as_it_was_said(middle, tmp_path):
    result = leave.leave("files", source=middle, out=tmp_path / "files")
    assert (result["written"], result["different"]) == (4, 0) and result["messages checked"] == 3 * len(make_exports.NASTY) + 3
    notes = "".join(p.read_bytes().decode("utf-8") for p in (tmp_path / "files" / "markdown").glob("*.md"))
    for words in make_exports.NASTY:
        assert words in notes
    assert (tmp_path / "files" / "outside-the-thread" / "conversations.json").is_file()


def test_the_name_they_had_is_the_name_on_the_page(middle, tmp_path):
    leave.to_files(middle, tmp_path / "files", called="Wren")
    leave.to_files(middle, tmp_path / "plain")
    page = next((tmp_path / "files" / "pages").glob("*33333333*")).read_text(encoding="utf-8")
    assert "<span>Wren</span>" in page and "<span>You</span>" in page and "claude-ai-cloud" not in page
    plain = next((tmp_path / "plain" / "pages").glob("*000000000000*")).read_text(encoding="utf-8")
    assert "<span>ChatGPT</span>" in plain and "gpt-4o · " in plain


def test_a_page_runs_nothing_and_calls_nobody(middle, tmp_path):
    leave.leave("files", source=middle, out=tmp_path / "files")
    pages = list((tmp_path / "files").rglob("*.html"))
    assert len(pages) == 5
    for page in pages:
        text = page.read_text(encoding="utf-8")
        assert "default-src 'none'" in text and "<script>alert" not in text and "<b>bold" not in text
        assert not re.search(r"(src|href)=[\"']?(https?:)?//", text)
    index = (tmp_path / "files" / "index.html").read_text(encoding="utf-8")
    assert "Invented &lt;0&gt; &amp; co" in index and index.count("<li>") == 4


def test_a_title_never_chooses_a_path(tmp_path):
    folder = tmp_path / "in"
    (folder / "-chatgpt").mkdir(parents=True)
    (folder / "outside-the-thread").mkdir()
    (folder / "-chatgpt" / "a.jsonl").write_text('{"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"role": "user", "content": "hi"}}\n')
    (folder / "outside-the-thread" / "conversations.json").write_text(json.dumps([{"source": "chatgpt", "file": "a.jsonl", "name": "../../../evil"}]))
    leave.to_files(folder, tmp_path / "files")
    assert sorted(p.name for p in (tmp_path / "files" / "pages").iterdir()) == ["2026-01-01_a.html"]


def test_somebody_elses_folder_is_refused(middle, tmp_path):
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine" / "letter.txt").write_text("mine")
    with pytest.raises(PlainError, match="not empty"):
        leave.leave("files", source=middle, out=tmp_path / "mine")
    assert [p.name for p in (tmp_path / "mine").iterdir()] == ["letter.txt"]


def test_the_same_files_twice(middle, tmp_path):
    leave.to_files(middle, tmp_path / "files")
    before = {p: p.read_bytes() for p in (tmp_path / "files").rglob("*") if p.is_file()}
    leave.to_files(middle, tmp_path / "files")
    assert before == {p: p.read_bytes() for p in (tmp_path / "files").rglob("*") if p.is_file()}


# ── from Hermes ────────────────────────────────────────────────────────────

CALL = json.dumps([{"id": "c1", "type": "function", "function": {"name": "terminal", "arguments": '{"cmd": "ls"}'}}])


def test_a_hermes_conversation_comes_out_whole(store, tmp_path):
    path, session = store
    session("20261224_a", [{"role": "user", "content": "  hello \n"},
                           {"role": "assistant", "content": "there", "reasoning": "hm", "tool_calls": CALL},
                           {"role": "tool", "content": "[tool error]\nno such file", "tool_call_id": "c1"},
                           {"role": "user", "content": "\x00json:" + json.dumps([{"type": "text", "text": "look"}, {"type": "image_url"}])}])
    before = path.read_bytes()
    result = from_hermes.convert(path, tmp_path / "out")
    assert path.read_bytes() == before
    assert result["counts"]["conversations written"] == 1 and result["counts"]["pictures and files left in Hermes"] == 1
    said = transcripts.turns(tmp_path / "out" / "-hermes" / "20261224_a.jsonl")
    assert [x["who"] for x in said] == ["user", "assistant", "tool", "user"]
    assert said[0]["text"] == "  hello \n" and said[1]["thinking"] == "hm" and said[1]["calls"] == [{"id": "c1", "name": "terminal", "input": {"cmd": "ls"}}]
    assert said[2]["error"] is True and said[2]["text"] == "no such file" and said[3]["text"] == "look"
    assert said[0]["at"] == "2025-06-15T15:06:40.250Z"
    assert transcripts.title_of(transcripts.index_of(tmp_path / "out")["20261224_a.jsonl"]) == "A title"


def test_what_the_import_had_added_stays_behind_and_the_name_comes_back(store, tmp_path):
    path, session = store
    crumb = {"imported_from": "claude_code", "original_session_id": "11111111-aaaa-4bbb-8ccc-000000000000"}
    session("s1", [{"role": "user", "content": from_hermes.OPENER_START + " and so on]"}, {"role": "assistant", "content": "a", "tool_calls": CALL},
                   {"role": "tool", "content": from_hermes.STAND_IN_REPLY, "tool_call_id": "c1"},
                   {"role": "system", "content": "a token reminder", "active": 0}], config=crumb)
    result = from_hermes.convert(path, tmp_path / "out")
    text = (tmp_path / "out" / "-hermes" / "11111111-aaaa-4bbb-8ccc-000000000000.jsonl").read_text()
    assert "SAVESELF" not in text and "a token reminder" in text
    assert result["counts"]["lines SAVESELF had added at the import"] == 2


def test_the_sentences_of_the_import_are_the_ones_we_leave_behind():
    engine = (Path(cli.__file__).parent / "importer" / "valxos_saveself_import.py").read_text(encoding="utf-8")
    assert from_hermes.OPENER_START in engine and f'"{from_hermes.STAND_IN_REPLY}"' in engine
    assert f'TOOL_ERROR_MARK = "{from_hermes.TOOL_ERROR_MARK.strip()}"' in engine


def test_undone_messages_are_beside_the_conversation_not_in_it(store, tmp_path):
    path, session = store
    session("s1", [{"role": "user", "content": "kept"}, {"role": "user", "content": "undone", "active": 0}])
    from_hermes.convert(path, tmp_path / "out")
    assert "undone" not in (tmp_path / "out" / "-hermes" / "s1.jsonl").read_text()
    assert [m["text"] for m in json.loads((tmp_path / "out" / "outside-the-thread" / "undone-s1.json").read_text())] == ["undone"]


def test_a_compaction_keeps_its_place(store, tmp_path):
    path, session = store
    session("s1", [{"role": "user", "content": "old", "active": 0, "compacted": 1}, {"role": "assistant", "content": "older", "active": 0, "compacted": 1},
                   {"role": "user", "content": "the summary"}, {"role": "assistant", "content": "new"}])
    from_hermes.convert(path, tmp_path / "out")
    assert [x["who"] for x in transcripts.turns(tmp_path / "out" / "-hermes" / "s1.jsonl")] == ["user", "assistant", "compaction", "summary", "assistant"]


def test_hermes_may_be_running_and_an_empty_session_is_no_conversation(store, tmp_path):
    path, session = store
    session("s1", [{"role": "user", "content": "hi"}])
    session("s2", [])
    busy = sqlite3.connect(path)
    busy.execute("PRAGMA journal_mode=WAL")
    busy.execute("BEGIN IMMEDIATE")
    busy.execute("UPDATE sessions SET title = 'being written'")
    try:
        result = from_hermes.convert(path, tmp_path / "out")
    finally:
        busy.rollback()
        busy.close()
    assert (result["counts"]["conversations written"], result["counts"]["sessions without a word"]) == (1, 1)


@pytest.mark.parametrize("content", [b"not a database at all, sorry", b""])
def test_a_file_that_is_no_store_is_refused_in_a_sentence(tmp_path, content):
    (tmp_path / "state.db").write_bytes(content)
    with pytest.raises(PlainError, match="not a Hermes session store"):
        from_hermes.convert(tmp_path / "state.db", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_from_hermes_straight_to_claude_code_leaves_no_copy_behind(store, tmp_path, monkeypatch):
    path, session = store
    session("s1", [{"role": "user", "content": "SECRET words"}])
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path / "tmp"))
    result = leave.leave("claude-code", store=path, claude_home=tmp_path / "claude", project=tmp_path / "p")
    assert result["written"] == 1 and list((tmp_path / "tmp").iterdir()) == []


# ── the proof itself ───────────────────────────────────────────────────────

def test_the_proof_sees_every_kind_of_loss(middle, tmp_path):
    origin = next(p for p in transcripts.conversations(middle) if p.parent.name == "-claude-ai")
    good = read(origin)
    assert proof.compare(origin, origin) == []

    def spoiled(change):
        records = json.loads(json.dumps(good))
        change(records)
        path = tmp_path / "spoiled.jsonl"
        path.write_text("".join(transcripts.line_of(r) for r in records), encoding="utf-8")
        return proof.compare(origin, path)

    def strip(records):
        records[0]["message"]["content"] = records[0]["message"]["content"].strip()

    def shift(records):
        records[1]["timestamp"] = records[1]["timestamp"].replace(":00.", ":01.")

    def swap(records):
        records[0]["message"], records[2]["message"] = records[2]["message"], records[0]["message"]

    def lose_a_thought(records):
        for r in records:
            if isinstance(r["message"]["content"], list):
                r["message"]["content"] = [b for b in r["message"]["content"] if b["type"] != "thinking"]

    def lose_a_result(records):
        for r in records:
            if isinstance(r["message"]["content"], list):
                r["message"]["content"] = [b for b in r["message"]["content"] if b["type"] != "tool_result"]

    for change in (lambda r: r.pop(), lambda r: r.pop(0), strip, shift, swap, lose_a_thought, lose_a_result):
        found = spoiled(change)
        assert found, change
        assert not any(w in " ".join(found) for w in ("again", "lantern", "thought\n"))


def test_a_loss_on_the_way_is_said_and_changes_the_exit_code(middle, tmp_path, monkeypatch):
    honest = leave._for_claude_code
    monkeypatch.setattr(leave, "_for_claude_code", lambda *a: honest(*a).replace("again", "agian"))
    result = to_claude(middle, tmp_path)
    assert result["different"] >= 2 and leave.exit_code(result) == 3
    assert any("NOT the same" in line for line in leave.lines(result))


# ── the command ────────────────────────────────────────────────────────────

def test_the_command_prints_counts_never_words(middle, store, tmp_path, capsys):
    path, session = store
    session("s1", [{"role": "user", "content": "SECRET words"}], title="SECRET title")
    assert cli.main(["leave", "--to", "files", "--source", str(middle), "--out", str(tmp_path / "files")]) == 0
    assert cli.main(["leave", "--to", "files", "--from-hermes", "--state-db", str(path), "--out", str(tmp_path / "files2")]) == 0
    assert cli.main(["leave", "--to", "claude-code", "--from-hermes", "--state-db", str(path), "--claude-home", str(tmp_path / "c"),
                     "--project", str(tmp_path / "p q")]) == 0
    said = capsys.readouterr().out
    assert "SECRET" not in said and "lantern" not in said and "Invented" not in said
    assert "claude --resume" in said and "p q'" in said


def test_a_wrong_folder_is_a_sentence_not_a_traceback(tmp_path, capsys):
    assert cli.main(["leave", "--to", "files", "--source", str(tmp_path / "nowhere"), "--out", str(tmp_path / "o")]) == 2
    assert cli.main(["leave", "--to", "files", "--from-hermes", "--state-db", str(tmp_path / "none.db"), "--out", str(tmp_path / "o")]) == 2
    said = capsys.readouterr().out
    assert "no such folder" in said and "no session store there" in said and "Traceback" not in said


def test_claude_code_is_only_offered_where_it_is(tmp_path, monkeypatch, capsys, middle):
    from saveself_core import cli
    from saveself_core.page import gestures

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(leave, "_CLAUDE_CODE", ("~/.local/bin/claude",))
    assert not leave.claude_code() and "claude-code" not in gestures.can()["to"]
    assert cli.main(["leave", "--to", "claude-code", "--source", str(middle)]) == 0
    said = capsys.readouterr().out
    assert "Claude Code is not on this computer" in said and "saved-conversations, a folder made for that" in said
    assert not leave.claude_code()  # what we wrote ourselves does not make it look installed
    (tmp_path / ".claude.json").write_text("{}")
    assert leave.claude_code() and "claude-code" in gestures.can()["to"]
    (tmp_path / ".claude.json").unlink()
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    (tmp_path / ".local" / "bin" / "claude").write_text("#!/bin/sh\n")
    (tmp_path / ".local" / "bin" / "claude").chmod(0o755)
    assert leave.claude_code()
