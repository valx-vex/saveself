import json
import os
import stat
import zipfile

from saveself_core import chatgpt, cli, convert_claude_ai

T = 1700000000


def node(parent, role=None, parts=None, ct="text", t=None, hidden=False, to="all", mid=None, extra=None):
    if role is None:
        return {"parent": parent, "message": None}
    meta = {"is_visually_hidden_from_conversation": True} if hidden else {}
    meta.update(extra or {})
    content = {"content_type": ct, "parts": parts} if ct in ("text", "multimodal_text") else {"content_type": ct, "text": parts}
    return {"parent": parent, "message": {"id": mid, "author": {"role": role}, "create_time": t, "metadata": meta,
                                          "recipient": to, "content": content}}


def conv(cid="c-1", gpt=None):
    return {"conversation_id": cid, "title": "SECRET_title", "create_time": T, "update_time": T + 9, "current_node": "z",
            "gizmo_id": gpt, "mapping": {
                "r": node(None),
                "a": node("r", "user", [{"content_type": "audio_transcription", "text": "said aloud"},
                                        {"content_type": "real_time_user_audio_video_asset_pointer"}], "multimodal_text", T + 1),
                "x": node("a", "assistant", ["rewound answer"], t=T + 2),
                "b": node("a", "assistant", ["  kept answer\n"], t=T + 3),
                "b2": node("b", "assistant", ["and a second one"], t=T + 4),
                "th": node("b2", "assistant", "a private thought", "thoughts", T + 5),
                "cv": node("th", "assistant", '{"content": "the canvas story"}', "code", T + 6, to="canmore.create_textdoc"),
                "tl": node("cv", "tool", ["tool said"], t=T + 7),
                "h": node("tl", "user", ["hidden words"], t=T + 8, hidden=True),
                "z": node("h", "user", [{"content_type": "image_asset_pointer"}, "typed under a picture"], "multimodal_text",
                          T + 9, extra={"attachments": [{"name": "photo.png"}]})}}


def export(tmp_path, chunks, name="export.zip"):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as z:
        for part, convs in chunks.items():
            z.writestr(part, json.dumps(convs))
    return path


def records(file):
    return [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]


def said(record):
    content = record["message"]["content"]
    return content if isinstance(content, str) else [b["text"] for b in content]


def convert(tmp_path, *convs, out="out", **options):
    path = export(tmp_path, {"conversations.json": list(convs)}, name=f"{out}.zip")
    summary = chatgpt.write_export(path, tmp_path / out, **options)
    return summary, tmp_path / out


def test_the_exact_words_each_message_apart_with_its_identity(tmp_path):
    _, out = convert(tmp_path, conv())
    got = records(out / "-chatgpt" / "c-1.jsonl")
    assert [r["type"] for r in got] == ["user", "assistant", "assistant", "user"]
    assert said(got[0]) == "said aloud"
    assert said(got[1]) == ["  kept answer\n"] and said(got[2]) == ["and a second one"]
    assert said(got[3]) == "typed under a picture"
    assert [r["saveself"] for r in got] == [{"from": "chatgpt", "id": i} for i in ("a", "b", "b2", "z")]
    assert [r["timestamp"] for r in got][:2] == ["2023-11-14T22:13:21.000Z", "2023-11-14T22:13:23.000Z"]
    assert [r["parentUuid"] for r in got] == [None] + [r["uuid"] for r in got[:-1]]


def test_the_same_export_gives_the_same_bytes(tmp_path):
    _, one = convert(tmp_path, conv(), out="one", keep_branches=True)
    _, two = convert(tmp_path, conv(), out="two", keep_branches=True)
    files = sorted(p.relative_to(one) for p in one.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(two) for p in two.rglob("*") if p.is_file())
    for f in files:
        assert (one / f).read_bytes() == (two / f).read_bytes(), f


def test_nothing_is_left_behind_in_silence(tmp_path):
    summary, out = convert(tmp_path, conv())
    assert summary["messages_left_by_branching"] == 1
    assert summary["left_out"] == {"thoughts": 1, "to_a_tool": 1, "tool": 1, "hidden": 1}
    assert summary["non_text_parts"] == {"real_time_user_audio_video_asset_pointer": 1, "image_asset_pointer": 1}
    assert summary["files_not_imported"] == 1
    aside = json.loads((out / "outside-the-thread" / "c-1.json").read_text(encoding="utf-8"))
    assert [(a["message_id"], a["text"]) for a in aside] == [("cv", '{"content": "the canvas story"}')]
    lines = "\n".join(chatgpt.summary_lines(summary))
    assert "thoughts 1" in lines and "left out by branching" in lines and "story" not in lines


def test_keep_branches_writes_the_other_answer_as_its_own_take(tmp_path):
    summary, out = convert(tmp_path, conv(), keep_branches=True)
    (take,) = (out / "-chatgpt-alternate-takes").glob("*.jsonl")
    assert [said(r) for r in records(take)] == ["said aloud", ["rewound answer"]]
    assert summary["alternate_takes"] == 1 and summary["kept_as_alternate_takes"] == 1


def test_split_files_old_file_and_an_unpacked_folder(tmp_path):
    path = export(tmp_path, {"conversations-000.json": [conv("c-1")], "conversations-001.json": [conv("c-2")],
                             "shared_conversations.json": [{"id": "not-a-conversation"}]})
    assert chatgpt.write_export(path, tmp_path / "a")["written"] == 2
    folder = tmp_path / "unpacked"
    folder.mkdir()
    (folder / "conversations.json").write_text(json.dumps([conv("c-3")]), encoding="utf-8")
    assert chatgpt.write_export(folder, tmp_path / "b")["written"] == 1


def test_one_custom_gpt_only(tmp_path):
    summary, out = convert(tmp_path, conv("c-1", "g-example"), conv("c-2"), gpt="g-example")
    assert (summary["read"], summary["written"]) == (2, 1)


def test_hostile_ids_and_a_broken_conversation(tmp_path, capsys):
    broken = {"conversation_id": "bad", "mapping": {"a": "SECRET_not_a_node"}, "current_node": "a"}
    worse = {"conversation_id": "worse", "mapping": {"a": {"parent": None, "message": "SECRET_text"}}, "current_node": "a"}
    summary, out = convert(tmp_path, conv("../../escape"), broken, worse, conv("c-9"))
    assert summary["written"] == 2 and summary["empty"] + sum(summary["failed"].values()) == 2
    assert not list(tmp_path.glob("*.jsonl"))
    assert all(p.parent == out / "-chatgpt" for p in out.rglob("*.jsonl"))


def test_private_files_and_never_a_word_on_screen(tmp_path, capsys):
    path = export(tmp_path, {"conversations.json": [conv()]})
    assert cli.main(["convert", "--from", "chatgpt", str(path), "--out", str(tmp_path / "out")]) == 0
    printed = capsys.readouterr()
    for word in ("said aloud", "kept answer", "SECRET_title", "canvas story", "hidden words"):
        assert word not in printed.out + printed.err
    file = tmp_path / "out" / "-chatgpt" / "c-1.jsonl"
    assert stat.S_IMODE(os.stat(file).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(tmp_path / "out").st_mode) == 0o700


def test_two_sources_share_one_folder_and_one_index(tmp_path):
    claude = tmp_path / "conversations.json"
    claude.write_text(json.dumps([{"uuid": "aaaa-1", "name": "n", "chat_messages": [
        {"uuid": "m1", "sender": "human", "text": "hello", "created_at": "2026-01-01T00:00:00Z"}]}]), encoding="utf-8")
    convert_claude_ai.write_export(claude, tmp_path / "out")
    convert(tmp_path, conv())
    convert_claude_ai.write_export(claude, tmp_path / "out")
    index = json.loads((tmp_path / "out" / "outside-the-thread" / "conversations.json").read_text(encoding="utf-8"))
    assert sorted((e["source"], e["file"]) for e in index) == [("chatgpt", "c-1.jsonl"), ("claude-ai", "aaaa-1.jsonl")]
    entry = next(e for e in index if e["source"] == "chatgpt")
    assert entry["name"] == "SECRET_title" and entry["messages_in_thread"] == 4


def test_a_claude_export_given_to_the_chatgpt_reader_says_so(tmp_path, capsys):
    path = tmp_path / "conversations.json"
    path.write_text(json.dumps([{"uuid": "x", "chat_messages": []}]), encoding="utf-8")
    assert cli.main(["convert", "--from", "chatgpt", str(path), "--out", str(tmp_path / "out")]) == 2
    assert "no conversation found" in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_an_id_cannot_overwrite_the_index(tmp_path):
    _, out = convert(tmp_path, conv("conversations"))
    index = json.loads((out / "outside-the-thread" / "conversations.json").read_text(encoding="utf-8"))
    assert index[0]["name"] == "SECRET_title" and index[0]["file"] != "conversations.jsonl"
