"""The page: it answers this computer only, to the one who holds the key, and does nothing the commands do not do.
Everything here is synthetic (alice and the assistant talk about a garden)."""
import http.client
import json
import os
import stat
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest

from saveself_core import page
from saveself_core.page import gestures
from saveself_core.page.library import CLOSE, OPEN, Library

NIL = "00000000-0000-4000-8000-000000000000"


def claude_export(path, said, name="a garden", cid="c0000001-aaaa-4bbb-8ccc-000000000001"):
    messages, parent = [], NIL
    for n, text in enumerate(said):
        at = f"2026-03-01T10:{n:02d}:00.000000+00:00"
        messages.append({"uuid": f"m{n}", "parent_message_uuid": parent, "sender": "assistant" if n % 2 else "human", "created_at": at,
                         "text": text, "content": [{"type": "text", "text": text, "start_timestamp": at}], "attachments": [], "files": []})
        parent = f"m{n}"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("conversations.json", json.dumps([{"uuid": cid, "name": name, "summary": "", "created_at": messages[0]["created_at"],
                                                      "updated_at": messages[-1]["created_at"], "chat_messages": messages}]))


SAID = ["Where did I leave the lantern?", "On the third step, beside the crème brûlée.", "I went back. The frost had gone.", "Then it was a good morning."]


@pytest.fixture
def desk(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    claude_export(home / "Downloads" / "data.zip", SAID)
    (home / "Downloads" / "holiday.zip").write_bytes(b"PK\x05\x06" + bytes(18))
    (home / "Downloads" / "broken.zip").write_bytes(b"not a zip")
    opened = []
    monkeypatch.setattr(page.webbrowser, "open", opened.append)
    server = page.make_server(home / "SAVESELF", home)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    port = server.server_address[1]

    def ask(path, body=None, key=server.key, host=None, raw=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        h = {"X-Saveself-Key": key} if key else {}
        h.update({"Host": host} if host else {}, **headers)
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        c.request("GET" if data is None else "POST", path, body=data, headers=h)
        r = c.getresponse()
        text = r.read()
        c.close()
        return r.status, (json.loads(text) if r.getheader("Content-Type", "").startswith("application/json") else text), r

    def wait(job):
        until = time.time() + 60
        while time.time() < until:
            state = ask(f"/api/job?id={job['id']}")[1]
            if state["done"]:
                return state
            time.sleep(0.05)
        raise AssertionError("the work did not end")

    yield type("Desk", (), {"home": home, "root": home / "SAVESELF", "ask": staticmethod(ask), "wait": staticmethod(wait),
                            "server": server, "port": port, "opened": opened})
    server.shutdown()
    server.server_close()
    server.desk.library.close()


def read_the_export(desk):
    found = desk.ask("/api/look", {})[1]["found"]
    assert [(f["name"], f["kind"]) for f in found] == [("data.zip", "claude-ai")]
    state = desk.wait(desk.ask("/api/read", {"key": found[0]["key"]})[1])
    assert state["code"] == 0, state["lines"]
    return state


# ── who may speak to it ──

def test_it_listens_on_this_computer_only(desk):
    assert desk.server.server_address[0] == "127.0.0.1"


def test_the_page_itself_holds_no_key_and_loads_nothing_from_outside(desk):
    fonts = [f"/fonts/{f.name}" for f in (page.STATIC / "fonts").glob("*.woff2")]
    assert len(fonts) == 6
    for path in fonts:
        assert desk.ask(path, key=None)[2].getheader("Content-Type") == "font/woff2"
    assert desk.ask("/fonts/../index.html", key=None)[0] == 403
    for path in ("/", "/app.js", "/app.css"):
        status, text, r = desk.ask(path, key=None)
        assert status == 200
        assert desk.server.key.encode() not in text
        assert b"https://" not in text
        assert "default-src 'none'" in r.getheader("Content-Security-Policy")
        assert r.getheader("Access-Control-Allow-Origin") is None


@pytest.mark.parametrize("path, body", [("/api/start", None), ("/api/search?q=lantern", None), ("/api/look", {}), ("/api/quit", {})])
def test_without_the_key_nothing_answers(desk, path, body):
    for key in (None, "", "wrong"):
        assert desk.ask(path, body, key=key)[0] == 403


def test_another_name_for_this_computer_is_refused(desk):
    """A site can make its own name point at 127.0.0.1: the browser would then let it read the answers."""
    for host in ("evil.example", f"evil.example:{desk.port}", "127.0.0.1", f"127.0.0.1:{desk.port + 1}"):
        assert desk.ask("/api/start", host=host)[0] == 403
        assert desk.ask("/", host=host)[0] == 403
    assert desk.ask("/api/start", host=f"localhost:{desk.port}")[0] == 200


def test_another_site_is_refused_even_with_the_key(desk):
    assert desk.ask("/api/quit", {}, Origin="https://evil.example")[0] == 403
    assert desk.ask("/api/start", Origin="null")[0] == 403
    assert desk.ask("/api/start", Origin=f"http://127.0.0.1:{desk.port}")[0] == 200


def test_the_key_stays_out_of_what_a_browser_sends():
    server = page.make_server(Path("/nowhere"), Path("/nowhere"))
    try:
        before, key = page.address(server).split("#")
        assert key == server.key and server.key not in before
    finally:
        server.server_close()


def test_a_second_start_shows_the_page_that_is_open(desk, monkeypatch):
    page._say_where(desk.server)
    assert stat.S_IMODE(os.stat(desk.root / page.OPEN).st_mode) == 0o600
    assert page.serve(desk.root, desk.home) == 0
    assert desk.opened == [page.address(desk.server)]


@pytest.mark.parametrize("left", ["", "not json", "[]", '{"port": 1, "key": "x"}', '{"port": "x"}'])
def test_what_an_earlier_run_left_behind_does_not_stop_a_new_one(tmp_path, left):
    (tmp_path / page.OPEN).write_text(left)
    assert page.already_open(tmp_path) is None


def test_it_closes_by_itself_once_nobody_is_there(tmp_path):
    began = time.monotonic()
    assert page.serve(tmp_path / "SAVESELF", tmp_path, open_browser=False, idle=0.4) == 0
    assert 0.3 < time.monotonic() - began < 10
    assert not (tmp_path / "SAVESELF" / page.OPEN).exists()


# ── what it reads ──

def test_from_an_export_in_the_downloads_to_one_sentence(desk):
    read_the_export(desk)
    start = desk.ask("/api/start")[1]
    assert [(t["source"], t["conversations"], t["messages"]) for t in start["read"]] == [("claude-ai", 1, 4)]
    assert start["folder"] == "~/SAVESELF"
    assert start["mac"] is (sys.platform == "darwin")  # only there does the system ask about the Downloads
    assert start["goes"] == {"stay": "~/SAVESELF", "files": "~/SAVESELF/files", "hermes": "~/.hermes/state.db", "claude-code": "~/.claude/projects"}
    found = desk.ask("/api/search?q=third%20step")[1]["found"]
    assert len(found) == 1 and found[0]["title"] == "a garden" and found[0]["role"] == "assistant"
    assert f"{OPEN}third step{CLOSE}" in found[0]["excerpt"]
    whole = desk.ask(f"/api/conversation?id={found[0]['id']}")[1]
    assert [m["text"] for m in whole["said"]] == SAID


def test_the_page_can_only_ask_for_a_file_this_program_offered(desk):
    for key in (str(desk.home / "Downloads" / "data.zip"), "../../etc/passwd", ""):
        assert desk.ask("/api/read", {"key": key})[0] == 404


def test_a_dropped_file_is_read_and_our_copy_goes_away(desk):
    raw = (desk.home / "Downloads" / "data.zip").read_bytes()
    status, got, _ = desk.ask("/api/drop?name=mine.zip", raw=raw)
    assert status == 200 and got["kind"] == "claude-ai" and got["name"] == "mine.zip"
    assert len(list((desk.root / ".incoming").iterdir())) == 1
    assert desk.wait(desk.ask("/api/read", {"key": got["key"]})[1])["code"] == 0
    assert list((desk.root / ".incoming").iterdir()) == []
    assert (desk.home / "Downloads" / "data.zip").read_bytes() == raw


def test_a_file_that_is_not_an_export_is_said_so_and_not_kept(desk):
    status, got, _ = desk.ask("/api/drop?name=x.zip", raw=b"hello")
    assert status == 422 and "not an export" in got["error"]
    assert list((desk.root / ".incoming").iterdir()) == []


def test_the_folder_is_readable_by_its_owner_alone(desk):
    read_the_export(desk)
    desk.ask("/api/name", {"source": "claude-ai", "called": "Wren"})
    for path in [desk.root, *desk.root.rglob("*")]:
        assert stat.S_IMODE(os.stat(path).st_mode) & 0o077 == 0, path


def test_claude_code_is_read_where_it_is_and_only_once_asked(desk):
    projects = desk.home / ".claude" / "projects" / "-tmp-garden"
    projects.mkdir(parents=True)
    line = {"type": "user", "timestamp": "2026-04-01T10:00:00.000Z", "message": {"role": "user", "content": "The quince is in flower."}}
    (projects / "s1.jsonl").write_text(json.dumps(line) + "\nnot json\n", encoding="utf-8")
    before = (projects / "s1.jsonl").read_bytes()
    assert "claude-code" in desk.ask("/api/start")[1]["here"]
    assert desk.ask("/api/start")[1]["read"] == []
    assert desk.wait(desk.ask("/api/read-here", {"kind": "claude-code"})[1])["code"] == 0
    assert len(desk.ask("/api/search?q=quince")[1]["found"]) == 1
    assert (projects / "s1.jsonl").read_bytes() == before
    assert desk.ask("/api/go", {"to": "claude-code", "source": "claude-code"})[0] in (404, 422)


# ── a name, and the way out ──

def test_the_name_they_had_is_kept_and_can_be_taken_back(desk):
    read_the_export(desk)
    assert desk.ask("/api/name", {"source": "claude-ai", "called": "  Wren \n"})[1]["called"] == {"claude-ai": "Wren"}
    assert desk.ask("/api/start")[1]["called"] == {"claude-ai": "Wren"}
    assert desk.ask("/api/name", {"source": "claude-ai", "called": ""})[1]["called"] == {}


def test_to_plain_files_with_the_name_they_had(desk):
    if "files" not in gestures.can()["to"]:
        pytest.skip("this version has no way out to files")
    read_the_export(desk)
    desk.ask("/api/name", {"source": "claude-ai", "called": "Wren"})
    state = desk.wait(desk.ask("/api/go", {"to": "files", "source": "claude-ai"})[1])
    assert state["code"] == 0, state["lines"]
    pages = list((desk.root / "files" / "claude-ai" / "pages").glob("*.html"))
    assert len(pages) == 1 and "Wren" in pages[0].read_text(encoding="utf-8")
    assert desk.ask("/api/open-files", {"source": "claude-ai"})[0] == 200
    assert desk.opened == [(desk.root / "files" / "claude-ai" / "index.html").as_uri()]
    assert [t["source"] for t in desk.ask("/api/start")[1]["read"]] == ["claude-ai"]  # the pages are not a source


@pytest.mark.parametrize("to, source", [("the-moon", "claude-ai"), ("files", "../.."), ("files", "nothing-here")])
def test_it_goes_nowhere_it_does_not_know(desk, to, source):
    read_the_export(desk)
    assert desk.ask("/api/go", {"to": to, "source": source})[0] in (404, 422)
    assert desk.ask("/api/open-files", {"source": source + "x"})[0] == 404


def test_an_error_never_carries_a_piece_of_a_chat(desk, monkeypatch):
    def broken(*args, **kwargs):
        raise ValueError("SECRET WORDS")

    monkeypatch.setattr(desk.server.desk.library, "search", broken)
    status, got, _ = desk.ask("/api/search?q=x")
    assert status == 500 and "ValueError" in got["error"] and "SECRET" not in json.dumps(got)


# ── the library ──

def transcript(folder, name, *said):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text("".join(json.dumps(
        {"type": who, "timestamp": f"2026-05-01T10:0{n}:00.000Z", "message": {"role": who, "content": text}}, ensure_ascii=False) + "\n"
        for n, (who, text) in enumerate(said)), encoding="utf-8")


def test_the_index_follows_the_files(tmp_path):
    lib = Library(tmp_path)
    folder = tmp_path / "chatgpt" / "-chatgpt"
    transcript(folder, "a.jsonl", ("user", "one pear tree"), ("assistant", "two pear trees"))
    lib.refresh()
    assert lib.totals()[0]["messages"] == 2
    transcript(folder, "a.jsonl", ("user", "one plum tree"))
    transcript(folder, "b.jsonl", ("user", "a boat"))
    lib.refresh()
    assert not lib.search("pear") and lib.search("plum") and lib.totals()[0]["conversations"] == 2
    (folder / "a.jsonl").unlink()
    lib.refresh()
    assert not lib.search("plum") and lib.totals()[0]["conversations"] == 1
    lib.close()


def test_a_sentence_is_found_without_its_accents_or_its_marks(tmp_path):
    lib = Library(tmp_path)
    transcript(tmp_path / "chatgpt" / "-chatgpt", "a.jsonl", ("user", "Don't touch the crème brûlée!"), ("assistant", "I won’t."))
    lib.refresh()
    for wanted in ("creme brulee", "DON'T TOUCH", "touch brul", '"crème" OR NEAR(', "crème*"):
        assert bool(lib.search(wanted)) == (wanted != '"crème" OR NEAR('), wanted
    assert lib.search("…") == [] and lib.search("") == []
    lib.close()


def test_the_page_names_the_house_the_commands_would_use(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "elsewhere"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "mine"))
    (tmp_path / "mine" / "projects" / "-one-of-theirs").mkdir(parents=True)
    (tmp_path / ".hermes").mkdir()
    (tmp_path / ".hermes" / "state.db").touch()  # the house nobody uses: it is not offered
    start = page.Desk(tmp_path / "SAVESELF", tmp_path).start()
    assert start["goes"]["hermes"] == "~/elsewhere/state.db" and start["goes"]["claude-code"] == "~/mine/projects"
    assert "claude-code" in start["here"] and "hermes" not in start["here"]


# ── a computer that opened the zip by itself ──

def unzipped(zipped, into):
    into.mkdir(parents=True)
    with zipfile.ZipFile(zipped) as z:
        z.extractall(into)
    return into


def test_a_folder_in_the_downloads_is_an_export_too(desk):
    unzipped(desk.home / "Downloads" / "data.zip", desk.home / "Downloads" / "data-2026-12-24")
    (desk.home / "Downloads" / "data.zip").unlink()  # Safari throws it away
    (desk.home / "Downloads" / "my photos").mkdir()
    found = desk.ask("/api/look", {})[1]["found"]
    assert [(f["name"], f["kind"]) for f in found] == [("data-2026-12-24", "claude-ai")] and found[0]["bytes"] > 100
    assert desk.wait(desk.ask("/api/read", {"key": found[0]["key"]})[1])["code"] == 0
    assert desk.ask("/api/start")[1]["read"][0]["conversations"] == 1
    assert (desk.home / "Downloads" / "data-2026-12-24" / "conversations.json").is_file()  # theirs has not moved


def test_a_folder_dropped_on_the_page_arrives_in_parts(desk):
    folder, of = unzipped(desk.home / "Downloads" / "data.zip", desk.home / "somewhere"), "0123456789abcdef"
    part = (folder / "conversations.json").read_bytes()
    assert desk.ask(f"/api/drop?of={of}&name=conversations.json", raw=part)[1] == {"part": True}
    got = desk.ask("/api/gather", {"of": of, "name": "somewhere"})[1]
    assert (got["kind"], got["name"]) == ("claude-ai", "somewhere")
    assert desk.wait(desk.ask("/api/read", {"key": got["key"]})[1])["code"] == 0
    assert not list((desk.root / ".incoming").iterdir())  # our copy is gone


@pytest.mark.parametrize("of, name", [("..", "conversations.json"), ("0123456789abcdef", "../conversations.json"), ("0123456789abcdef", "x.json"),
                                      ("0123456789abcdeg", "conversations.json"), ("0123456789abcdef/..", "conversations.json")])
def test_a_part_cannot_choose_where_it_goes(desk, of, name):
    from urllib.parse import quote
    before = sorted(str(p) for p in desk.home.rglob("*") if ".incoming" not in str(p) and "SAVESELF" not in str(p))
    assert desk.ask(f"/api/drop?of={quote(of, safe='')}&name={quote(name, safe='')}", raw=b"{}")[0] == 422
    assert desk.ask("/api/gather", {"of": of, "name": "x"})[0] == 422
    assert sorted(str(p) for p in desk.home.rglob("*") if ".incoming" not in str(p) and "SAVESELF" not in str(p)) == before


def test_a_folder_that_holds_something_else_says_so(desk):
    assert desk.ask("/api/drop?of=0123456789abcdef&name=conversations.json", raw=b'{"nothing": 1}')[1] == {"part": True}
    status, answer, _ = desk.ask("/api/gather", {"of": "0123456789abcdef", "name": "x"})
    assert status == 422 and "conversations.json" in answer["error"] and not list((desk.root / ".incoming").iterdir())


def test_the_folder_we_made_does_not_look_like_claude_code(desk, monkeypatch):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    from saveself_core.leave import project_folder
    ours = project_folder(desk.home / ".claude", Path(os.path.realpath(desk.home / "saved-conversations")))
    ours.mkdir(parents=True)
    assert "claude-code" not in desk.ask("/api/start")[1]["here"]
    (ours.parent / "-a-project-of-theirs").mkdir()
    assert "claude-code" in desk.ask("/api/start")[1]["here"]


def test_a_broken_link_in_the_downloads_does_not_hide_the_export_beside_it(tmp_path):
    export = tmp_path / "claude.zip"
    with zipfile.ZipFile(export, "w") as z:
        z.writestr("conversations.json", json.dumps([{"uuid": "c", "chat_messages": []}]))
    (tmp_path / "gone.zip").symlink_to(tmp_path / "nowhere")
    (tmp_path / "conversations-000.json").symlink_to(tmp_path / "nowhere-either")
    assert [f["name"] for f in gestures.look_in(tmp_path)] == ["claude.zip"]


def test_the_words_come_back_and_nobody_is_said_to_be_in_a_folder():
    """A stranger opened ~/SAVESELF because the page said she could stop there, and her Mac could not open one file of it."""
    static = Path(__file__).resolve().parent.parent / "saveself_core" / "page" / "static"
    app, page = (static / "app.js").read_text(encoding="utf-8"), (static / "index.html").read_text(encoding="utf-8")
    assert '"Their"} words are in ${ARRIVED[to][0]}.`' in app and '"is" : "are"' not in app
    assert "Their words and yours are there, whole, in a form your computer cannot open by itself" in page and "take the plain files" in page
    readme = (static.parents[2] / "README.md").read_text(encoding="utf-8")
    assert "Before you ever remove SAVESELF, take the plain files" in readme
