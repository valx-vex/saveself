"""The claude.ai export reader: a conversation of the cloud site becomes a Claude Code transcript that SAVESELF
already knows how to import. Everything here is synthetic (alice and the assistant talk about a garden)."""
import json
import os
import stat
import zipfile
from pathlib import Path

from saveself_core import cli, convert_claude_ai as cc

ROOT = "00000000-0000-4000-8000-000000000000"
CONV_1 = "c0000001-aaaa-4bbb-8ccc-000000000001"
CONV_2 = "c0000002-aaaa-4bbb-8ccc-000000000002"


def msg(uuid, parent, sender, created, content=None, text=None, attachments=(), files=()):
    content = content if content is not None else [{"type": "text", "text": text or ""}]
    if text is None:
        text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
    return {
        "uuid": uuid, "parent_message_uuid": parent, "sender": sender, "created_at": created, "updated_at": created,
        "text": text, "content": content, "attachments": list(attachments), "files": list(files),
    }


def text_block(t, ts="2026-03-01T10:00:00.000000+00:00"):
    return {"type": "text", "text": t, "start_timestamp": ts, "stop_timestamp": ts, "flags": None, "citations": []}


def conversation(uuid=CONV_1, name="a garden", messages=()):
    return {"uuid": uuid, "name": name, "summary": "", "created_at": "2026-03-01T10:00:00.000000+00:00",
            "updated_at": "2026-03-01T11:00:00.000000+00:00", "account": {"uuid": "acc"}, "chat_messages": list(messages)}


def read_lines(path):
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines()]


def a_rich_conversation():
    """alice asks, the assistant thinks, writes, calls a tool, gets its result, answers; a token budget and an
    injected block ride along; alice attaches a file and a document."""
    t = "2026-03-01T10:00:0%d.000000+00:00"
    return conversation(messages=[
        msg("m1", ROOT, "human", t % 1, content=[text_block("hello, let us talk about the garden", t % 1),
                                                  {"type": "document", "title": "plan.txt", "file_uuid": "f1"}],
            attachments=[{"file_name": "plan.txt", "file_size": 12, "file_type": "txt", "extracted_content": "TEXT OF THE PLAN"}],
            files=[{"file_name": "photo.png", "file_uuid": "f2"}]),
        msg("m2", "m1", "assistant", t % 2, content=[
            {"type": "token_budget", "remaining": 1000, "start_timestamp": t % 2, "stop_timestamp": t % 2, "flags": None},
            {"type": "injected_prompt_block", "prompt": "PIECE ADDED BY THE SITE", "injection_source": "memory",
             "initial_turn_only": True, "skip_on_truncated_continuation": False, "start_timestamp": t % 2,
             "stop_timestamp": t % 2, "flags": None},
            {"type": "thinking", "thinking": "let me think", "signature": "SIG123", "summaries": [], "cut_off": False,
             "truncated": False, "hidden": False, "thinking_hidden": False, "alternative_display_type": None,
             "start_timestamp": t % 2, "stop_timestamp": t % 2, "flags": None},
            text_block("I look at the plan", t % 2),
            {"type": "tool_use", "id": "toolu_A", "name": "create_file", "input": {"path": "memory.md", "text": "x"},
             "message": "", "start_timestamp": t % 3, "stop_timestamp": t % 3, "flags": None},
            {"type": "tool_result", "tool_use_id": "toolu_A", "name": "create_file", "is_error": False,
             "content": [{"type": "text", "text": "file written"}], "start_timestamp": t % 4, "stop_timestamp": t % 4, "flags": None},
            text_block("there, it is written", t % 5),
        ]),
        msg("m3", "m2", "human", "2026-03-01T10:01:00.000000+00:00", text="thank you"),
        msg("m4", "m3", "assistant", "2026-03-01T10:02:00.000000+00:00", text="you are welcome"),
    ])


def test_the_branch_of_the_latest_message_is_kept_the_others_are_counted():
    conv = conversation(messages=[
        msg("m1", ROOT, "human", "2026-03-01T10:00:00.000000+00:00", text="first"),
        msg("m2", "m1", "assistant", "2026-03-01T10:00:05.000000+00:00", text="answer A (left behind)"),
        msg("m3", "m1", "assistant", "2026-03-01T10:05:00.000000+00:00", text="answer B (the latest)"),
        msg("m4", "m3", "human", "2026-03-01T10:06:00.000000+00:00", text="next"),
    ])
    res = cc.convert_conversation(conv)
    dumped = [json.dumps(r, ensure_ascii=False) for r in res["records"]]
    assert any("answer B" in t for t in dumped) and not any("answer A" in t for t in dumped)
    assert res["counts"]["messages_in_thread"] == 3
    assert res["counts"]["messages_left_by_branching"] == 1


def test_an_assistant_message_is_cut_at_each_tool_result():
    recs = cc.convert_conversation(a_rich_conversation())["records"]
    shapes = [(r["type"], [b["type"] for b in r["message"]["content"]] if isinstance(r["message"]["content"], list) else "text")
              for r in recs]
    assert shapes[0] == ("user", "text")
    assert shapes[1] == ("assistant", ["thinking", "text", "tool_use"])
    assert shapes[2] == ("user", ["tool_result"])
    assert shapes[3] == ("assistant", ["text"])
    assert recs[0]["parentUuid"] is None
    for before, after in zip(recs, recs[1:]):
        assert after["parentUuid"] == before["uuid"]  # an unbroken chain, as in a real transcript
    result = recs[2]["message"]["content"][0]
    assert result["tool_use_id"] == "toolu_A" and result["content"] == [{"type": "text", "text": "file written"}]
    call = recs[1]["message"]["content"][2]
    assert call["id"] == "toolu_A" and call["name"] == "create_file"


def test_thoughts_keep_their_signature_and_tool_calls_are_kept():
    res = cc.convert_conversation(a_rich_conversation())
    assert res["records"][1]["message"]["content"][0] == {"type": "thinking", "thinking": "let me think", "signature": "SIG123"}
    assert res["counts"]["blocks"]["thinking"] == 1 and res["counts"]["blocks"]["tool_use"] == 1


def test_the_injected_block_leaves_the_thread_and_is_never_lost_the_budget_is_counted():
    res = cc.convert_conversation(a_rich_conversation())
    assert "PIECE ADDED BY THE SITE" not in json.dumps(res["records"], ensure_ascii=False)
    assert len(res["outside_thread"]) == 1
    kept = res["outside_thread"][0]
    assert kept["prompt"] == "PIECE ADDED BY THE SITE" and kept["message_uuid"] == "m2" and kept["injection_source"] == "memory"
    assert res["counts"]["left_out"] == {"injected_prompt_block": 1, "token_budget": 1}


def test_attached_files_become_text_with_their_name_and_images_are_flagged():
    first = cc.convert_conversation(a_rich_conversation())["records"][0]["message"]["content"]
    assert "hello, let us talk about the garden" in first
    assert "plan.txt" in first and "TEXT OF THE PLAN" in first
    assert "photo.png" in first and "not imported" in first


def test_an_unknown_block_type_is_counted_and_does_not_break_the_conversion():
    conv = conversation(messages=[
        msg("m1", ROOT, "human", "2026-03-01T10:00:00.000000+00:00", text="hi"),
        msg("m2", "m1", "assistant", "2026-03-01T10:00:05.000000+00:00",
            content=[{"type": "hologram", "x": 1}, text_block("ok")]),
    ])
    res = cc.convert_conversation(conv)
    assert res["counts"]["unknown_types"] == {"hologram": 1}
    assert res["records"][-1]["message"]["content"] == [{"type": "text", "text": "ok"}]


def test_a_tool_call_without_a_result_does_not_crash():
    conv = conversation(messages=[
        msg("m1", ROOT, "human", "2026-03-01T10:00:00.000000+00:00", text="do it"),
        msg("m2", "m1", "assistant", "2026-03-01T10:00:05.000000+00:00",
            content=[text_block("trying"), {"type": "tool_use", "id": "toolu_Z", "name": "web_search", "input": {"q": "x"}}]),
    ])
    res = cc.convert_conversation(conv)
    assert [b["type"] for b in res["records"][-1]["message"]["content"]] == ["text", "tool_use"]


def test_a_message_without_content_falls_back_on_its_text_field():
    conv = conversation(messages=[msg("m1", ROOT, "human", "2026-03-01T10:00:00.000000+00:00", content=[], text="only the text field")])
    conv["chat_messages"][0]["content"] = []
    assert cc.convert_conversation(conv)["records"][0]["message"]["content"] == "only the text field"


def test_the_conversion_is_deterministic_to_the_byte(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    cc.write_export(export, tmp_path / "a")
    cc.write_export(export, tmp_path / "b")
    a = next((tmp_path / "a").rglob("*.jsonl")).read_bytes()
    b = next((tmp_path / "b").rglob("*.jsonl")).read_bytes()
    assert a == b and len(a) > 0


def test_timestamps_are_iso_z_and_never_go_back():
    stamps = [r["timestamp"] for r in cc.convert_conversation(a_rich_conversation())["records"]]
    assert all(t.endswith("Z") and "T" in t for t in stamps)
    assert stamps == sorted(stamps)


def test_a_zip_is_read_as_a_stream_even_with_chunks_of_seven_bytes(tmp_path):
    convs = [a_rich_conversation(), conversation(uuid=CONV_2, messages=[
        msg("n1", ROOT, "human", "2026-03-02T10:00:00.000000+00:00", text="é line")])]
    z_path = tmp_path / "conversations-000.zip"
    with zipfile.ZipFile(z_path, "w") as z:
        z.writestr("conversations.json", json.dumps(convs, ensure_ascii=False))
    for chunk in (7, 64, 8 * 1024 * 1024):
        assert list(cc.iter_conversations(z_path, chunk=chunk)) == convs


def test_a_folder_or_a_bare_json_work_like_a_zip(tmp_path):
    convs = [a_rich_conversation()]
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder" / "conversations.json").write_text(json.dumps(convs), encoding="utf-8")
    (tmp_path / "bare.json").write_text(json.dumps(convs), encoding="utf-8")
    assert list(cc.iter_conversations(tmp_path / "folder")) == convs
    assert list(cc.iter_conversations(tmp_path / "bare.json")) == convs


def test_only_the_conversations_whose_id_starts_with_a_prefix_can_be_taken(tmp_path):
    convs = [a_rich_conversation(), conversation(uuid=CONV_2, messages=[
        msg("n1", ROOT, "human", "2026-03-02T10:00:00.000000+00:00", text="the other one")])]
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(convs), encoding="utf-8")
    summary = cc.write_export(export, tmp_path / "out", uuids=["c0000002"])
    assert summary["written"] == 1 and summary["read"] == 2
    assert sorted(p.name for p in (tmp_path / "out").rglob("*.jsonl")) == [f"{CONV_2}.jsonl"]


def test_the_output_is_private_and_the_blocks_outside_the_thread_have_their_own_folder(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    out = tmp_path / "out"
    cc.write_export(export, out)
    assert stat.S_IMODE(os.stat(out).st_mode) == 0o700
    for d in out.rglob("*"):
        if d.is_dir():
            assert stat.S_IMODE(os.stat(d).st_mode) == 0o700, d
    # the folder SAVESELF reads only holds transcripts; what the site added lives elsewhere
    assert not list((out / "-claude-ai").glob("*.json"))
    assert list((out / "outside-the-thread").glob("*.json"))


def test_the_command_prints_counts_and_never_a_line_of_a_conversation(tmp_path, capsys):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    code = cc.main([str(export), str(tmp_path / "out")])
    printed = capsys.readouterr().out
    assert code == 0
    for secret in ("let us talk about the garden", "TEXT OF THE PLAN", "PIECE ADDED BY THE SITE", "let me think",
                   "c0000001", "plan.txt", "memory.md"):
        assert secret not in printed, secret
    assert "conversations read: 1" in printed and "transcripts written: 1" in printed
    assert "thinking 1" in printed and "tool_use 1" in printed


def test_the_converted_thread_reads_like_a_claude_code_transcript(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    cc.write_export(export, tmp_path / "out")
    lines = read_lines(next((tmp_path / "out" / "-claude-ai").glob("*.jsonl")))
    assert {l["sessionId"] for l in lines} == {CONV_1}
    assert all(l["isSidechain"] is False and l["cwd"].startswith("/claude-ai/") for l in lines)
    assistant = [l for l in lines if l["type"] == "assistant"][0]
    assert assistant["message"]["role"] == "assistant" and assistant["message"]["id"].startswith("msg_")
    assert assistant["message"]["model"]


def test_a_file_that_is_not_an_export_is_refused_with_a_plain_message(tmp_path, capsys):
    bad = tmp_path / "conversations.json"
    bad.write_text('{"not": "an array"}', encoding="utf-8")
    assert cc.main([str(bad), str(tmp_path / "out")]) == 2
    assert "cannot read this export" in capsys.readouterr().err


def test_a_message_dated_before_its_parent_does_not_send_the_thread_back_in_time():
    conv = conversation(messages=[
        msg("m1", ROOT, "human", "2026-03-01T10:00:05.000000+00:00", text="first"),
        msg("m2", "m1", "assistant", "2026-03-01T10:00:01.000000+00:00", text="a clock that ran slow"),
        msg("m3", "m2", "human", "2026-03-01T10:00:09.000000+00:00", text="last"),
    ])
    stamps = [r["timestamp"] for r in cc.convert_conversation(conv)["records"]]
    assert stamps == ["2026-03-01T10:00:05.000Z", "2026-03-01T10:00:05.000Z", "2026-03-01T10:00:09.000Z"]


def test_a_folder_that_already_exists_with_looser_rights_is_made_private(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir(mode=0o755)
    os.chmod(out, 0o755)
    cc.write_export(export, out)
    assert stat.S_IMODE(os.stat(out).st_mode) == 0o700


def test_search_results_keep_their_title_link_and_text_and_references_are_noted():
    conv = conversation(messages=[
        msg("m1", ROOT, "human", "2026-03-01T10:00:00.000000+00:00", text="search the web"),
        msg("m2", "m1", "assistant", "2026-03-01T10:00:05.000000+00:00", content=[
            {"type": "tool_use", "id": "toolu_S", "name": "web_search", "input": {"query": "gardens"}},
            {"type": "tool_result", "tool_use_id": "toolu_S", "name": "web_search", "is_error": False, "content": [
                {"type": "knowledge", "title": "All about gardens", "url": "https://example.org/gardens",
                 "text": "Gardens need water.", "is_citable": True, "is_missing": False, "metadata": {}, "links": []},
                {"type": "rag_reference", "uri": "doc://plan", "mime_type": "text/plain", "doc_uuid": "d1", "start": 0, "end": 5,
                 "extras": {}, "ingestion_date": "2026-01-01"},
                {"type": "hologram", "x": 1},
            ]},
            text_block("done", "2026-03-01T10:00:09.000000+00:00"),
        ]),
    ])
    res = cc.convert_conversation(conv)
    parts = res["records"][2]["message"]["content"][0]["content"]
    flat = " ".join(p["text"] for p in parts)
    assert "All about gardens" in flat and "https://example.org/gardens" in flat and "Gardens need water." in flat
    assert "doc://plan" in flat
    assert res["counts"]["non_text_results"] == 1  # only the part nobody knows


def test_older_exports_have_tool_calls_without_an_id_they_get_one_and_their_results_pair_in_order():
    conv = conversation(messages=[
        msg("m1", ROOT, "human", "2026-03-01T10:00:00.000000+00:00", text="two searches please"),
        msg("m2", "m1", "assistant", "2026-03-01T10:00:05.000000+00:00", content=[
            {"type": "tool_use", "id": None, "name": "artifacts", "input": {"a": 1}},
            {"type": "tool_result", "tool_use_id": None, "name": "artifacts", "is_error": False, "content": [{"type": "text", "text": "r1"}]},
            {"type": "tool_use", "name": "artifacts", "input": {"a": 2}},
            {"type": "tool_result", "name": "artifacts", "is_error": False, "content": [{"type": "text", "text": "r2"}]},
            text_block("both done", "2026-03-01T10:00:09.000000+00:00"),
        ]),
    ])
    res = cc.convert_conversation(conv)
    calls = [b for r in res["records"] if r["type"] == "assistant" for b in r["message"]["content"] if b["type"] == "tool_use"]
    results = [b for r in res["records"] if r["type"] == "user" and isinstance(r["message"]["content"], list)
               for b in r["message"]["content"] if b["type"] == "tool_result"]
    assert len(calls) == 2 and len(results) == 2
    assert calls[0]["id"] and calls[1]["id"] and calls[0]["id"] != calls[1]["id"]
    assert [r["tool_use_id"] for r in results] == [c["id"] for c in calls]  # each result answers its own call
    assert res["counts"]["synthetic_tool_ids"] == 2
    again = cc.convert_conversation(conv)
    assert [b["id"] for r in again["records"] if r["type"] == "assistant" for b in r["message"]["content"] if b["type"] == "tool_use"] == [c["id"] for c in calls]


def test_hermes_saveself_convert_turns_an_export_into_transcripts_and_says_what_to_do_next(tmp_path, capsys):
    export = tmp_path / "conversations-000.zip"
    with zipfile.ZipFile(export, "w") as z:
        z.writestr("conversations.json", json.dumps([a_rich_conversation()]))
    out = tmp_path / "out"
    code = cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(out)])
    printed = capsys.readouterr().out
    assert code == 0
    assert len(list((out / "-claude-ai").glob("*.jsonl"))) == 1
    assert "Next: saveself doctor --source" in printed and str(out) in printed
    for secret in ("let us talk about the garden", "TEXT OF THE PLAN", "PIECE ADDED BY THE SITE", "let me think", "memory.md"):
        assert secret not in printed, secret


def test_convert_needs_no_hermes_and_touches_no_store(tmp_path, capsys, monkeypatch):
    # no Hermes home, no store, no python of Hermes: nothing of the import's machinery may be asked for
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "does-not-exist"))
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    assert cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(tmp_path / "out")]) == 0
    assert not (tmp_path / "does-not-exist").exists()


def test_convert_takes_only_the_conversations_asked_for(tmp_path, capsys):
    convs = [a_rich_conversation(), conversation(uuid=CONV_2, messages=[
        msg("n1", ROOT, "human", "2026-03-02T10:00:00.000000+00:00", text="the other one")])]
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(convs), encoding="utf-8")
    assert cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(tmp_path / "out"), "--uuid", "c0000002"]) == 0
    assert [p.name for p in (tmp_path / "out" / "-claude-ai").glob("*.jsonl")] == [f"{CONV_2}.jsonl"]


def test_convert_refuses_what_is_not_an_export_with_a_plain_message(tmp_path, capsys):
    bad = tmp_path / "conversations.json"
    bad.write_text("[1, 2, 3]", encoding="utf-8")
    code = cli.main(["convert", "--from", "claude-ai", str(bad), "--out", str(tmp_path / "out")])
    printed = capsys.readouterr().out
    assert code == 2
    assert "no conversation found" in printed and "claude.ai" in printed


def test_convert_says_it_cannot_read_a_file_that_is_not_json_at_all(tmp_path, capsys):
    bad = tmp_path / "conversations.json"
    bad.write_text("this is not json", encoding="utf-8")
    assert cli.main(["convert", "--from", "claude-ai", str(bad), "--out", str(tmp_path / "out")]) == 2
    assert "cannot read this export" in capsys.readouterr().out



# ── the branches left behind, kept as alternate takes on request ────────────

def a_conversation_with_two_abandoned_branches():
    return conversation(messages=[
        msg("m1", ROOT, "human", "2026-03-01T10:00:00.000000+00:00", text="first"),
        msg("m2", "m1", "assistant", "2026-03-01T10:00:05.000000+00:00", text="answer A (left behind)"),
        msg("m2b", "m2", "human", "2026-03-01T10:00:20.000000+00:00", text="a follow-up on A"),
        msg("m3", "m1", "assistant", "2026-03-01T10:01:00.000000+00:00", text="answer C (left behind too)"),
        msg("m4", "m1", "assistant", "2026-03-01T10:05:00.000000+00:00", text="answer B (the latest)"),
        msg("m5", "m4", "human", "2026-03-01T10:06:00.000000+00:00", text="next"),
    ])


def test_by_default_the_other_branches_are_left_out_and_counted_as_before():
    res = cc.convert_conversation(a_conversation_with_two_abandoned_branches())
    assert res["alternate_takes"] == []
    assert res["counts"]["messages_left_by_branching"] == 3


def test_with_keep_branches_each_abandoned_branch_becomes_its_own_take_with_the_shared_start():
    res = cc.convert_conversation(a_conversation_with_two_abandoned_branches(), keep_branches=True)
    takes = res["alternate_takes"]
    assert [t["k"] for t in takes] == [1, 2]
    first = json.dumps(takes[0]["records"], ensure_ascii=False)
    assert "first" in first and "answer A" in first and "a follow-up on A" in first and "answer B" not in first
    second = json.dumps(takes[1]["records"], ensure_ascii=False)
    assert "first" in second and "answer C" in second and "answer A" not in second
    assert takes[0]["session_id"] == f"{CONV_1}-alt-m2b" and takes[1]["session_id"] == f"{CONV_1}-alt-m3"
    assert all(r["sessionId"] == takes[0]["session_id"] for r in takes[0]["records"])
    assert takes[0]["leaf_uuid"] == "m2b" and takes[0]["diverges_after"] == "m1"
    # the main thread is the same as without the option
    plain = cc.convert_conversation(a_conversation_with_two_abandoned_branches())
    assert res["records"] == plain["records"]
    assert res["counts"]["kept_as_alternate_takes"] == 3


def test_take_ids_are_distinct_so_the_takes_can_live_side_by_side_in_one_store():
    res = cc.convert_conversation(a_conversation_with_two_abandoned_branches(), keep_branches=True)
    every = [r["uuid"] for r in res["records"]] + [r["uuid"] for t in res["alternate_takes"] for r in t["records"]]
    assert len(every) == len(set(every))


def test_the_takes_are_written_in_their_own_folder_with_an_index_and_stay_off_by_default(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_conversation_with_two_abandoned_branches()]), encoding="utf-8")
    cc.write_export(export, tmp_path / "plain")
    assert not (tmp_path / "plain" / "-claude-ai-alternate-takes").exists()
    summary = cc.write_export(export, tmp_path / "kept", keep_branches=True)
    takes_dir = tmp_path / "kept" / "-claude-ai-alternate-takes"
    assert sorted(p.name for p in takes_dir.glob("*.jsonl")) == [f"{CONV_1}-alt-m2b.jsonl", f"{CONV_1}-alt-m3.jsonl"]
    assert stat.S_IMODE(os.stat(takes_dir).st_mode) == 0o700
    index = json.loads((tmp_path / "kept" / "outside-the-thread" / "alternate-takes.json").read_text(encoding="utf-8"))
    assert [(e["conversation_uuid"], e["take"], e["diverges_after"]) for e in index] == [(CONV_1, 1, "m1"), (CONV_1, 2, "m1")]
    assert summary["alternate_takes"] == 2
    # the main thread folder still holds one transcript
    assert len(list((tmp_path / "kept" / "-claude-ai").glob("*.jsonl"))) == 1


def test_the_command_has_the_option_off_by_default_and_says_what_it_does(tmp_path, capsys):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_conversation_with_two_abandoned_branches()]), encoding="utf-8")
    assert cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(tmp_path / "a")]) == 0
    assert "alternate takes written: 0" not in capsys.readouterr().out  # nothing said about takes nobody asked for
    assert cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(tmp_path / "b"), "--keep-branches"]) == 0
    printed = capsys.readouterr().out
    assert "alternate takes written: 2" in printed
    assert cc.main([str(export), str(tmp_path / "c"), "--keep-branches"]) == 0
    assert "alternate takes written: 2" in capsys.readouterr().out



# ── an export from someone else is not trusted with file names ──────────────

def test_a_conversation_id_that_is_a_path_cannot_write_outside_the_output_folder(tmp_path):
    evil = conversation(uuid="../../../escaped", messages=[msg("m1", ROOT, "human", "2026-03-01T10:00:00.000000+00:00", text="hi"),
                                                            msg("m1b", "m1", "assistant", "2026-03-01T10:00:05.000000+00:00", text="hello")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([evil]), encoding="utf-8")
    out = tmp_path / "deep" / "out"
    cc.write_export(export, out, keep_branches=True)
    written = [p for p in tmp_path.rglob("*") if p.is_file() and p != export]
    assert written, "the conversation is still converted"
    for p in written:
        assert out in p.parents, f"{p} is outside {out}"
    assert not (tmp_path / "escaped.jsonl").exists() and not list(tmp_path.glob("*.jsonl"))


def test_an_odd_conversation_id_gets_a_safe_stable_file_name_and_keeps_its_id_inside(tmp_path):
    odd = conversation(uuid="a b/c:d\\e", messages=[msg("m1", ROOT, "human", "2026-03-01T10:00:00.000000+00:00", text="hi")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([odd]), encoding="utf-8")
    cc.write_export(export, tmp_path / "out")
    files = list((tmp_path / "out" / "-claude-ai").glob("*.jsonl"))
    assert len(files) == 1 and files[0].name.startswith("conv-") and "/" not in files[0].name
    again = cc.write_export(export, tmp_path / "out2")
    assert [p.name for p in (tmp_path / "out2" / "-claude-ai").glob("*.jsonl")] == [files[0].name]


def test_a_conversation_without_an_id_is_still_written_under_a_safe_name(tmp_path):
    odd = conversation(uuid="", messages=[msg("m1", ROOT, "human", "2026-03-01T10:00:00.000000+00:00", text="hi")])
    del odd["uuid"]
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([odd]), encoding="utf-8")
    summary = cc.write_export(export, tmp_path / "out")
    assert summary["written"] == 1
    name = next((tmp_path / "out" / "-claude-ai").glob("*.jsonl")).name
    assert name.startswith("conv-") and name != ".jsonl"


# ═══════════════════════════════════════════════════════════════════════════
# The second review: what an export from a stranger can do. Every test below was written before the code it asks for.
# ═══════════════════════════════════════════════════════════════════════════

import pytest

T = "2026-03-01T10:00:%02d.000000+00:00"


def tu(id=None, name="search", **extra):
    b = {"type": "tool_use", "id": id, "name": name, "input": {"q": 1}}
    b.update(extra)
    return b


def tr(id=None, text="a result", is_error=False):
    return {"type": "tool_result", "tool_use_id": id, "name": "search", "is_error": is_error,
            "content": [{"type": "text", "text": text}]}


def thread_of(*assistant_messages):
    """alice speaks, an assistant message answers (one per list of blocks), alice says 'go on', and so on."""
    messages, parent, n = [], ROOT, 0
    for i, blocks in enumerate(assistant_messages):
        n += 1
        messages.append(msg(f"h{i}", parent, "human", T % (n * 2), text=f"question {i}"))
        messages.append(msg(f"a{i}", f"h{i}", "assistant", T % (n * 2 + 1), content=blocks))
        parent = f"a{i}"
    return conversation(messages=messages)


def blocks_of(records, kind):
    out = []
    for r in records:
        content = r["message"]["content"]
        if isinstance(content, list):
            out += [b for b in content if b["type"] == kind]
    return out


def assert_pairing_invariants(records):
    """What the engine's replay needs: every result answers ONE call that came before it, every call id is a
    non-empty string used once, every call has a name."""
    announced, answered = [], set()
    for r in records:
        content = r["message"]["content"]
        if not isinstance(content, list):
            continue
        for b in content:
            if b["type"] == "tool_use":
                assert isinstance(b["id"], str) and b["id"], b
                assert b["id"] not in announced, f"id used twice: {b['id']}"
                assert isinstance(b["name"], str) and b["name"], b
                announced.append(b["id"])
            elif b["type"] == "tool_result":
                assert b["tool_use_id"] in announced, f"answers nothing: {b['tool_use_id']}"
                assert b["tool_use_id"] not in answered, f"answered twice: {b['tool_use_id']}"
                answered.add(b["tool_use_id"])


def engine_violations(tmp_path, monkeypatch, records):
    """Run the REAL engine (import, then its replay check) on these records, in a throwaway store."""
    pytest.importorskip("hermes_state")
    (tmp_path / "h").mkdir(exist_ok=True)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "h"))
    monkeypatch.setenv("HOME", str(tmp_path))
    engine = pytest.importorskip("saveself_core.importer.valxos_saveself_import")
    db = engine.SessionDB(db_path=tmp_path / "work.db")
    path = tmp_path / "t.jsonl"
    path.write_text("".join(cc._line(r) + "\n" for r in records), encoding="utf-8")
    try:
        out = engine.import_one_transcript(db, path, "run")
        return engine.validate_replayable(db.get_messages_as_conversation(out["hermes_session_id"]))
    finally:
        db.close()


# ── H1: the pairing of calls and results always replays ─────────────────────

H1_SHAPES = {
    "a result with no id and no call waiting": [[tr(None, "STRAYTEXT")]],
    "a result whose id matches no call": [[tu("A"), tr("Z", "STRAYTEXT")]],
    "two results for one call": [[tu("A"), tr("A", "R1"), tr("A", "STRAYTEXT")]],
    "a call id used in two messages of one thread": [[tu("A"), tr("A", "R1")], [tu("A"), tr("A", "R2")]],
    "a call with no name": [[tu("A", None), tr("A")]],
    "a call with an empty name": [[tu("A", ""), tr("A")]],
    "a call id that is not a string": [[tu(5), tr(5)]],
    "an id-less call followed by a result that has an id": [[tu(None), tr("X", "STRAYTEXT")]],
    "a result before its call": [[tr("A", "STRAYTEXT"), tu("A")]],
}


@pytest.mark.parametrize("shape", list(H1_SHAPES))
def test_whatever_the_pairing_in_the_export_the_engines_replay_accepts_the_transcript(shape, tmp_path, monkeypatch):
    res = cc.convert_conversation(thread_of(*H1_SHAPES[shape]))
    assert_pairing_invariants(res["records"])
    assert engine_violations(tmp_path, monkeypatch, res["records"]) == []


def test_a_result_that_answers_no_call_is_kept_as_a_note_and_counted():
    res = cc.convert_conversation(thread_of([tu("A"), tr("A", "R1"), tr("A", "STRAYTEXT")]))
    assert "STRAYTEXT" in json.dumps(res["records"])  # nothing is lost
    assert len(blocks_of(res["records"], "tool_result")) == 1
    assert res["counts"]["stray_tool_results"] == 1


def test_a_repeated_call_id_is_given_a_new_one_and_counted():
    res = cc.convert_conversation(thread_of([tu("A"), tr("A", "R1")], [tu("A"), tr("A", "R2")]))
    calls = blocks_of(res["records"], "tool_use")
    assert len({c["id"] for c in calls}) == 2 and calls[0]["id"] == "A"
    results = blocks_of(res["records"], "tool_result")
    assert [r["tool_use_id"] for r in results] == [c["id"] for c in calls]  # each result still answers its own call
    assert res["counts"]["duplicate_call_ids"] == 1


def test_a_call_without_a_name_is_called_unknown_tool():
    res = cc.convert_conversation(thread_of([tu("A", None), tr("A")]))
    assert blocks_of(res["records"], "tool_use")[0]["name"] == "unknown_tool"


def test_two_id_less_calls_then_their_results_pair_first_with_first():
    res = cc.convert_conversation(thread_of([tu(None, "one"), tu(None, "two"), tr(None, "R-ONE"), tr(None, "R-TWO")]))
    calls = blocks_of(res["records"], "tool_use")
    results = blocks_of(res["records"], "tool_result")
    assert [r["tool_use_id"] for r in results] == [calls[0]["id"], calls[1]["id"]]
    assert "R-ONE" in json.dumps(results[0]) and "R-TWO" in json.dumps(results[1])


def test_a_result_with_its_id_answers_that_call_even_when_it_comes_second():
    res = cc.convert_conversation(thread_of([tu("A"), tu("B"), tr("B", "R-B"), tr("A", "R-A")]))
    results = blocks_of(res["records"], "tool_result")
    assert [r["tool_use_id"] for r in results] == ["B", "A"]
    assert_pairing_invariants(res["records"])


def test_a_failed_call_stays_failed_and_a_good_one_is_not_marked():
    res = cc.convert_conversation(thread_of([tu("A"), tr("A", "bad", is_error=True), tu("B"), tr("B", "fine")]))
    results = blocks_of(res["records"], "tool_result")
    assert results[0].get("is_error") is True and "is_error" not in results[1]


# ── H2: an id-less result belongs to a call of its own message ──────────────

def test_an_id_less_result_never_pairs_with_a_call_of_an_earlier_message():
    res = cc.convert_conversation(thread_of([tu(None, "first")], [tu(None, "second"), tr(None, "R-SECOND")]))
    calls = {c["name"]: c["id"] for c in blocks_of(res["records"], "tool_use")}
    results = blocks_of(res["records"], "tool_result")
    assert [r["tool_use_id"] for r in results] == [calls["second"]]
    assert_pairing_invariants(res["records"])


# ── H3 and L6: a conversation with no parent links, a last message with no date ─

def test_without_parent_links_the_conversation_is_kept_whole_in_the_order_of_the_export_and_says_so():
    conv = conversation(messages=[
        msg("m1", None, "human", T % 1, text="first"), msg("m2", None, "assistant", T % 3, text="second"),
        msg("m3", None, "human", T % 2, text="third (a clock that ran slow)"), msg("m4", None, "assistant", T % 9, text="fourth"),
    ])
    res = cc.convert_conversation(conv)
    texts = [r["message"]["content"] if isinstance(r["message"]["content"], str) else r["message"]["content"][0]["text"]
             for r in res["records"]]
    assert texts == ["first", "second", "third (a clock that ran slow)", "fourth"]
    assert res["counts"]["no_parent_links"] == 1 and res["counts"]["messages_left_by_branching"] == 0
    stamps = [r["timestamp"] for r in res["records"]]
    assert stamps == sorted(stamps)


def test_without_parent_links_no_alternate_takes_are_invented():
    conv = conversation(messages=[msg("m1", None, "human", T % 1, text="a"), msg("m2", None, "assistant", T % 2, text="b")])
    assert cc.convert_conversation(conv, keep_branches=True)["alternate_takes"] == []


def test_a_single_message_is_not_a_conversation_without_links():
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="alone")])
    assert cc.convert_conversation(conv)["counts"]["no_parent_links"] == 0


def test_a_last_message_without_a_date_is_still_the_end_of_the_thread():
    last = msg("m3", "m2", "assistant", None, text="the last word, undated")
    last["created_at"] = None
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="q"), msg("m2", "m1", "assistant", T % 2, text="a"), last])
    res = cc.convert_conversation(conv)
    assert "the last word, undated" in json.dumps(res["records"]) and res["counts"]["messages_in_thread"] == 3


def test_two_leaves_with_the_same_date_the_later_one_in_the_export_wins():
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="q"),
                                  msg("x", "m1", "assistant", T % 2, text="FIRST-LISTED"),
                                  msg("y", "m1", "assistant", T % 2, text="SECOND-LISTED")])
    assert "SECOND-LISTED" in json.dumps(cc.convert_conversation(conv)["records"])


# ── M1: whole files only, and half an emoji does not stop anything ──────────

def test_half_an_emoji_in_the_export_is_replaced_not_fatal(tmp_path):
    bad = conversation(uuid=CONV_1, messages=[msg("m1", ROOT, "human", T % 1, text="before \ud83d after"),
                                              msg("m2", "m1", "assistant", T % 2, text="fine")])
    good = conversation(uuid=CONV_2, messages=[msg("g1", ROOT, "human", T % 1, text="hello"), msg("g2", "g1", "assistant", T % 2, text="hi")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([bad, good]), encoding="utf-8")
    summary = cc.write_export(export, tmp_path / "out")
    assert summary["written"] == 2 and not summary["stopped"] and not summary["failed"]
    lines = read_lines(tmp_path / "out" / "-claude-ai" / f"{CONV_1}.jsonl")  # every line parses
    assert len(lines) == 2 and "�" in json.dumps(lines, ensure_ascii=False)


def test_a_conversation_that_cannot_be_written_leaves_no_file_and_the_others_go_on(tmp_path, monkeypatch):
    first = conversation(uuid=CONV_1, messages=[msg("m1", ROOT, "human", T % 1, text="hello")])
    second = conversation(uuid=CONV_2, messages=[msg("n1", ROOT, "human", T % 1, text="BOOM-MARKER")])
    third = conversation(uuid="c0000003-aaaa-4bbb-8ccc-000000000003", messages=[msg("o1", ROOT, "human", T % 1, text="fine")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([first, second, third]), encoding="utf-8")
    real = cc._line

    def line(record):
        if "BOOM-MARKER" in json.dumps(record):
            raise ValueError("SECRET_boom")
        return real(record)

    monkeypatch.setattr(cc, "_line", line)
    summary = cc.write_export(export, tmp_path / "out")
    names = sorted(p.name for p in (tmp_path / "out" / "-claude-ai").iterdir())
    assert names == [f"{CONV_1}.jsonl", "c0000003-aaaa-4bbb-8ccc-000000000003.jsonl"]
    assert summary["written"] == 2 and dict(summary["failed"]) == {"ValueError": 1}
    assert not [p for p in (tmp_path / "out").rglob("*") if p.name.startswith(".part-") or p.suffix == ".tmp"]


def test_a_file_is_moved_into_place_only_when_complete_and_a_link_in_its_way_is_replaced_not_followed(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("KEEP ME", encoding="utf-8")
    place = tmp_path / "t.jsonl"
    place.symlink_to(victim)
    cc._write_whole(place, "new text\n")
    assert victim.read_text(encoding="utf-8") == "KEEP ME"
    assert not place.is_symlink() and place.read_text(encoding="utf-8") == "new text\n"
    assert stat.S_IMODE(os.stat(place).st_mode) == 0o600


def test_a_write_that_fails_leaves_nothing_behind(tmp_path, monkeypatch):
    def refuse(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError):
        cc._write_whole(tmp_path / "t.jsonl", "text")
    assert list(tmp_path.iterdir()) == []


def test_a_cut_download_keeps_what_was_complete_and_says_where_it_stopped(tmp_path, capsys):
    first = conversation(uuid=CONV_1, messages=[msg("m1", ROOT, "human", T % 1, text="SECRET_first")])
    second = conversation(uuid=CONV_2, messages=[msg("n1", ROOT, "human", T % 1, text="SECRET_second " * 50)])
    whole = json.dumps([first, second])
    export = tmp_path / "conversations.json"
    export.write_text(whole[: len(whole) - 200], encoding="utf-8")
    code = cc.main([str(export), str(tmp_path / "out")])
    printed = capsys.readouterr()
    assert code == 3 and "STOPPED" in printed.out
    assert [p.name for p in (tmp_path / "out" / "-claude-ai").iterdir()] == [f"{CONV_1}.jsonl"]
    assert "SECRET_" not in printed.out + printed.err
    assert len(read_lines(tmp_path / "out" / "-claude-ai" / f"{CONV_1}.jsonl")) == 1


# ── M2: a malformed conversation never stops the others and never shows a trace ─

def hostile(name):
    t = lambda n: T % n
    human = msg("m1", ROOT, "human", t(1), text="SECRET_question")
    shapes = {
        "a block with no type": [human, msg("m2", "m1", "assistant", t(2), content=[{"text": "SECRET_x"}])],
        "a block whose type is a dict": [human, msg("m2", "m1", "assistant", t(2), content=[{"type": {"a": 1}}])],
        "content that is a number": [human, dict(msg("m2", "m1", "assistant", t(2), text="SECRET_fallback"), content=5)],
        "content that is a dict": [human, dict(msg("m2", "m1", "assistant", t(2), text="SECRET_fallback"), content={"type": "text"})],
        "a human text block with a null text": [msg("m1", ROOT, "human", t(1), content=[{"type": "text", "text": None}], text="")],
        "a human text that is a number": [dict(msg("m1", ROOT, "human", t(1), text="x"), text=5, content=[])],
        "an attachment that is a string": [msg("m1", ROOT, "human", t(1), text="SECRET_q", attachments=["plan.txt"])],
        "a file that is a string": [msg("m1", ROOT, "human", t(1), text="SECRET_q", files=["photo.png"])],
        "an attachment text that is a number": [msg("m1", ROOT, "human", t(1), text="SECRET_q", attachments=[{"file_name": 7, "extracted_content": 9}])],
        "a knowledge part with a number for a title": [human, msg("m2", "m1", "assistant", t(2), content=[
            tu("A"), {"type": "tool_result", "tool_use_id": "A", "content": [{"type": "knowledge", "title": 5, "url": None, "text": None}]}])],
        "a thinking value that is a list": [human, msg("m2", "m1", "assistant", t(2), content=[{"type": "thinking", "thinking": ["SECRET_a"]}])],
        "a date before the year one": [msg("m1", ROOT, "human", "0001-01-01T00:00:00+05:00", text="SECRET_q")],
        "messages that are not objects": [None, 5, "SECRET_x", human],
        "a parent cycle": [dict(human, parent_message_uuid="m2"), msg("m2", "m1", "assistant", t(2), text="SECRET_a")],
        "the same message id twice": [human, msg("m1", "m1", "assistant", t(2), text="SECRET_a")],
        "a parent that is not in the conversation": [msg("m1", "nowhere", "human", t(1), text="SECRET_q")],
        "a tool call whose input is not an object": [human, msg("m2", "m1", "assistant", t(2), content=[tu("A", input=[1, 2])])],
    }
    return conversation(uuid=CONV_1, messages=shapes[name])


HOSTILE_NAMES = ["a block with no type", "a block whose type is a dict", "content that is a number", "content that is a dict",
                 "a human text block with a null text", "a human text that is a number", "an attachment that is a string",
                 "a file that is a string", "an attachment text that is a number", "a knowledge part with a number for a title",
                 "a thinking value that is a list", "a date before the year one", "messages that are not objects",
                 "a parent cycle", "the same message id twice", "a parent that is not in the conversation",
                 "a tool call whose input is not an object"]


@pytest.mark.parametrize("name", HOSTILE_NAMES)
def test_a_malformed_conversation_never_stops_the_others_and_never_shows_a_trace(name, tmp_path, capsys):
    good = conversation(uuid=CONV_2, messages=[msg("g1", ROOT, "human", T % 1, text="hello"), msg("g2", "g1", "assistant", T % 2, text="hi")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([hostile(name), good]), encoding="utf-8")
    code = cc.main([str(export), str(tmp_path / "out"), "--keep-branches"])
    printed = capsys.readouterr()
    assert code in (0, 3), printed
    assert (tmp_path / "out" / "-claude-ai" / f"{CONV_2}.jsonl").is_file()
    assert "Traceback" not in printed.out + printed.err and "SECRET_" not in printed.out + printed.err


def test_a_conversation_whose_conversion_fails_is_counted_by_the_name_of_the_error_only(tmp_path, capsys, monkeypatch):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")

    def boom(conv, keep_branches=False, lazy=False):
        raise RuntimeError("SECRET_boom")

    monkeypatch.setattr(cc, "convert_conversation", boom)
    code = cc.main([str(export), str(tmp_path / "out")])
    printed = capsys.readouterr()
    assert code == 3 and "RuntimeError" in printed.out and "SECRET_boom" not in printed.out + printed.err


def test_a_json_nested_far_too_deep_is_refused_with_a_plain_message(tmp_path, capsys):
    export = tmp_path / "conversations.json"
    export.write_text('[{"chat_messages": [], "x": ' + "[" * 200_000 + "]" * 200_000 + "}]", encoding="utf-8")
    code = cc.main([str(export), str(tmp_path / "out")])
    printed = capsys.readouterr()
    assert code in (2, 3) and "Traceback" not in printed.out + printed.err


def test_a_zip_that_is_not_a_zip_is_refused_with_a_plain_message(tmp_path, capsys):
    export = tmp_path / "conversations-000.zip"
    export.write_bytes(b"this is not a zip at all")
    code = cc.main([str(export), str(tmp_path / "out")])
    printed = capsys.readouterr()
    assert code == 2 and "cannot read this export" in printed.err and "Traceback" not in printed.err


def test_bytes_that_are_not_text_are_refused_with_a_plain_message(tmp_path, capsys):
    export = tmp_path / "conversations.json"
    export.write_bytes(b'[{"chat_messages": [], "name": "\xff\xfe\xfa"}]')
    code = cc.main([str(export), str(tmp_path / "out")])
    printed = capsys.readouterr()
    assert code == 2 and "cannot read this export" in printed.err and "Traceback" not in printed.err


def test_a_file_that_starts_with_a_byte_order_mark_is_read(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_bytes(b"\xef\xbb\xbf" + json.dumps([a_rich_conversation()]).encode("utf-8"))
    assert cc.write_export(export, tmp_path / "out")["written"] == 1


# ── M3: the names of the conversations are not lost ─────────────────────────

def test_the_name_and_summary_of_each_conversation_are_kept_in_an_index_and_never_printed(tmp_path, capsys):
    conv = conversation(uuid=CONV_1, name="SECRET_name of the garden chat", messages=[msg("m1", ROOT, "human", T % 1, text="hello")])
    conv["summary"] = "SECRET_summary"
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([conv]), encoding="utf-8")
    assert cc.main([str(export), str(tmp_path / "out")]) == 0
    printed = capsys.readouterr()
    assert "SECRET_" not in printed.out + printed.err and "conversations.json" in printed.out
    path = tmp_path / "out" / "outside-the-thread" / "conversations.json"
    index = json.loads(path.read_text(encoding="utf-8"))
    assert index == [{"file": f"{CONV_1}.jsonl", "source": "claude-ai", "conversation_uuid": CONV_1, "name": "SECRET_name of the garden chat",
                      "summary": "SECRET_summary", "created_at": conv["created_at"], "updated_at": conv["updated_at"],
                      "messages_in_thread": 1}]
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


# ── M4: the count is the number of files ────────────────────────────────────

def files_written(out):
    return [p for p in (Path(out) / "-claude-ai").glob("*.jsonl")]


def test_the_same_conversation_in_a_json_and_its_zip_is_written_once_and_the_count_says_so(tmp_path):
    folder = tmp_path / "export"
    folder.mkdir()
    (folder / "conversations.json").write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    with zipfile.ZipFile(folder / "conversations-000.zip", "w") as z:
        z.writestr("conversations.json", json.dumps([a_rich_conversation()]))
    summary = cc.write_export(folder, tmp_path / "out")
    assert summary["read"] == 2 and summary["written"] == 1 == len(files_written(tmp_path / "out"))
    assert summary["duplicates_skipped"] == 1


def test_two_different_conversations_with_the_same_id_are_both_kept(tmp_path):
    a = conversation(uuid=CONV_1, messages=[msg("a1", ROOT, "human", T % 1, text="ALPHA")])
    b = conversation(uuid=CONV_1, messages=[msg("b1", ROOT, "human", T % 1, text="BETA")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a, b]), encoding="utf-8")
    summary = cc.write_export(export, tmp_path / "out")
    files = files_written(tmp_path / "out")
    assert summary["written"] == 2 == len(files) and summary["ids_reused"] == 1
    assert {"ALPHA", "BETA"} == {w for p in files for w in ("ALPHA", "BETA") if w in p.read_text(encoding="utf-8")}


def test_two_different_conversations_without_an_id_get_two_files(tmp_path):
    a = conversation(uuid="", messages=[msg("a1", ROOT, "human", T % 1, text="ALPHA")])
    b = conversation(uuid="", messages=[msg("b1", ROOT, "human", T % 1, text="BETA")])
    del a["uuid"], b["uuid"]
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a, b]), encoding="utf-8")
    summary = cc.write_export(export, tmp_path / "out")
    assert summary["written"] == 2 == len(files_written(tmp_path / "out"))


@pytest.mark.parametrize("odd", ["a/../../x", "a.b", "a b", "a/b", "..", ".hidden", "a\\b", "x" * 300, "é"])
def test_an_id_that_is_not_a_plain_token_never_writes_outside_the_output_folder(odd, tmp_path):
    conv = conversation(uuid=odd, messages=[msg("m1", ROOT, "human", T % 1, text="hi"), msg("m2", "m1", "assistant", T % 2, text="yo")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([conv]), encoding="utf-8")
    out = tmp_path / "deep" / "out"
    assert cc.write_export(export, out, keep_branches=True)["written"] == 1
    written = [p for p in tmp_path.rglob("*") if p.is_file() and p != export]
    assert written and all(out in p.parents for p in written)
    assert all(p.name.startswith("conv-") for p in (out / "-claude-ai").glob("*.jsonl"))  # a stand-in name, never the id itself


# ── M6 and L8: the command line says what it does ───────────────────────────

def test_a_home_folder_in_the_output_path_is_expanded(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(elsewhere)
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    assert cc.main([str(export), "~/converted"]) == 0
    assert (home / "converted" / "-claude-ai").is_dir() and not (elsewhere / "~").exists()
    assert cli.main(["convert", "--from", "claude-ai", str(export), "--out", "~/converted-2"]) == 0
    assert (home / "converted-2" / "-claude-ai").is_dir() and not (elsewhere / "~").exists()


def test_an_export_that_is_not_there_is_said_before_anything_is_created(tmp_path, capsys):
    out = tmp_path / "out"
    assert cc.main([str(tmp_path / "nothing-here.zip"), str(out)]) == 2
    assert not out.exists()
    assert cli.main(["convert", "--from", "claude-ai", str(tmp_path / "nothing-here.zip"), "--out", str(out)]) == 2
    assert not out.exists()


def test_an_export_with_no_conversation_is_refused_the_same_way_by_both_doors(tmp_path, capsys):
    export = tmp_path / "conversations.json"
    export.write_text("[]", encoding="utf-8")
    assert cc.main([str(export), str(tmp_path / "a")]) == 2
    assert cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(tmp_path / "b")]) == 2


def test_an_output_folder_with_something_in_it_is_refused_and_left_as_it_was(tmp_path, capsys):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    (out / "an-old-file.txt").write_text("old", encoding="utf-8")
    assert cc.main([str(export), str(out)]) == 2
    assert "not empty" in capsys.readouterr().err
    assert [p.name for p in out.iterdir()] == ["an-old-file.txt"]
    assert cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(out)]) == 2


def test_an_output_that_is_a_file_is_refused_with_a_message_about_the_output(tmp_path, capsys):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    out = tmp_path / "out"
    out.write_text("a file", encoding="utf-8")
    assert cc.main([str(export), str(out)]) == 2
    printed = capsys.readouterr().err
    assert "output" in printed and "cannot read this export" not in printed


def test_the_command_stops_with_code_3_when_something_was_skipped_and_says_so(tmp_path, capsys, monkeypatch):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    monkeypatch.setattr(cc, "convert_conversation", lambda conv, keep_branches=False, lazy=False: (_ for _ in ()).throw(KeyError("SECRET_k")))
    assert cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(tmp_path / "out")]) == 3
    printed = capsys.readouterr()
    assert "KeyError" in printed.out + printed.err and "SECRET_k" not in printed.out + printed.err


# ── M5: what is printed is counts and nothing else ──────────────────────────

def marked_conversation(uuid, keep=False):
    t = lambda n: T % n
    conv = conversation(uuid=uuid, name="SECRET_name", messages=[
        msg("m1", ROOT, "human", t(1), content=[text_block("SECRET_human", t(1)), {"type": "document", "title": "SECRET_document", "file_uuid": "f"}],
            attachments=[{"file_name": "SECRET_attachment.txt", "extracted_content": "SECRET_attachment_body"}],
            files=[{"file_name": "SECRET_file.png", "file_uuid": "f2"}]),
        msg("m2", "m1", "assistant", t(2), content=[
            {"type": "injected_prompt_block", "prompt": "SECRET_injected", "injection_source": "SECRET_source"},
            {"type": "thinking", "thinking": "SECRET_thinking", "signature": "SECRET_signature"},
            tu("SECRET_callid", "SECRET_tool", input={"k": "SECRET_input"}),
            {"type": "tool_result", "tool_use_id": "SECRET_callid", "content": [{"type": "knowledge", "title": "SECRET_title", "url": "SECRET_url", "text": "SECRET_hit"}]},
            {"type": "SECRET_type", "x": "SECRET_unknown"}, text_block("SECRET_assistant", t(3))]),
        msg("m3", "m2", "human", t(4), text="SECRET_follow_up"),
        msg("m4", "m3", "assistant", t(5), text="SECRET_the_last_turn"),
        msg("m2b", "m1", "assistant", t(2), content=[{"type": "injected_prompt_block", "prompt": "SECRET_in_a_take"}, text_block("SECRET_a_take", t(2))]),
    ])
    conv["summary"] = "SECRET_summary"
    return conv


def test_nothing_of_a_conversation_is_ever_printed_on_any_path(tmp_path, capsys):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([marked_conversation(CONV_1)]), encoding="utf-8")
    runs = [lambda o: cc.main([str(export), str(o), "--keep-branches"]),
            lambda o: cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(o), "--keep-branches"]),
            lambda o: cc.main([str(export), str(o), "--uuid", "c0000001"]),
            lambda o: cc.main([str(export), str(o), "--uuid", "nothing-starts-like-this"])]
    for n, run in enumerate(runs):
        code = run(tmp_path / f"out{n}")
        printed = capsys.readouterr()
        assert code == 0, (n, printed)
        assert "SECRET" not in printed.out + printed.err, (n, [l for l in (printed.out + printed.err).splitlines() if "SECRET" in l])


def test_a_block_type_that_is_not_a_plain_word_is_called_other_in_what_is_printed(tmp_path, capsys):
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="q"),
                                  msg("m2", "m1", "assistant", T % 2, content=[{"type": "x ZZSECRETZZ \x1b[31m"}, {"type": "oddly_named_but_plain"}])])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([conv]), encoding="utf-8")
    assert cc.main([str(export), str(tmp_path / "out")]) == 0
    printed = capsys.readouterr().out
    assert "ZZSECRETZZ" not in printed and "\x1b" not in printed
    assert "other 1" in printed and "oddly_named_but_plain 1" in printed


def test_every_file_and_folder_that_is_written_is_private(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([marked_conversation(CONV_1)]), encoding="utf-8")
    cc.write_export(export, tmp_path / "out", keep_branches=True)
    seen = list((tmp_path / "out").rglob("*"))
    assert any(p.suffix == ".jsonl" for p in seen) and any(p.name == "alternate-takes.json" for p in seen)
    for p in seen:
        want = 0o700 if p.is_dir() else 0o600
        assert stat.S_IMODE(os.stat(p).st_mode) == want, p


# ── what each earlier mutant of the module would have let through ───────────

def test_the_flat_text_of_a_human_message_wins_over_its_blocks():
    conv = conversation(messages=[dict(msg("m1", ROOT, "human", T % 1, content=[text_block("FROM-A-BLOCK", T % 1)]), text="FROM-THE-FLAT-FIELD")])
    assert "FROM-THE-FLAT-FIELD" in json.dumps(cc.convert_conversation(conv)["records"])


def test_an_assistant_message_with_no_blocks_falls_back_on_its_flat_text():
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="q"), dict(msg("m2", "m1", "assistant", T % 2, content=[]), text="ONLY-THE-FLAT-FIELD")])
    assert "ONLY-THE-FLAT-FIELD" in json.dumps(cc.convert_conversation(conv)["records"])


def test_an_empty_thought_is_dropped_and_counted():
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="q"), msg("m2", "m1", "assistant", T % 2, content=[
        {"type": "thinking", "thinking": "  ", "signature": "S"}, text_block("answer", T % 3)])])
    res = cc.convert_conversation(conv)
    assert not blocks_of(res["records"], "thinking") and res["counts"]["empty_thoughts"] == 1


def test_a_message_takes_the_date_of_its_first_block():
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="q"), msg("m2", "m1", "assistant", "2026-03-01T10:00:02.000000+00:00", content=[
        text_block("early", "2026-03-01T10:00:03.000000+00:00"), text_block("late", "2026-03-01T10:00:08.000000+00:00")])])
    assert cc.convert_conversation(conv)["records"][1]["timestamp"] == "2026-03-01T10:00:03.000Z"


def test_a_part_of_a_result_that_is_not_text_is_replaced_by_a_note_and_counted():
    conv = thread_of([tu("A"), {"type": "tool_result", "tool_use_id": "A", "content": [{"type": "image", "source": "x"}]}])
    res = cc.convert_conversation(conv)
    assert "non-text part of a tool result" in json.dumps(res["records"]) and res["counts"]["non_text_results"] == 1


def test_a_file_that_only_has_a_name_is_counted_as_not_imported_but_one_that_came_with_its_text_is_not():
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="q",
                                      attachments=[{"file_name": "plan.txt", "extracted_content": "TEXT"}],
                                      files=[{"file_name": "plan.txt", "file_uuid": "f1"}, {"file_name": "photo.png", "file_uuid": "f2"}])])
    res = cc.convert_conversation(conv)
    dumped = json.dumps(res["records"])
    assert res["counts"]["files_not_imported"] == 1 and "[file attached, not imported: photo.png]" in dumped
    assert "not imported: plan.txt" not in dumped


def test_a_document_without_a_title_is_not_written_as_none():
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, content=[text_block("q", T % 1), {"type": "document", "file_uuid": "f"}])])
    dumped = json.dumps(cc.convert_conversation(conv)["records"])
    assert "None" not in dumped and "[document" not in dumped


def test_a_line_separator_inside_a_message_does_not_cut_the_transcript_in_two(tmp_path):
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="one two three\x85four")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([conv]), encoding="utf-8")
    cc.write_export(export, tmp_path / "out")
    path = tmp_path / "out" / "-claude-ai" / f"{CONV_1}.jsonl"
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1


def test_the_two_takes_of_a_conversation_say_where_they_leave_the_thread_even_after_two_shared_messages():
    conv = conversation(messages=[
        msg("m1", ROOT, "human", T % 1, text="q"), msg("m2", "m1", "assistant", T % 2, text="a"),
        msg("m3", "m2", "human", T % 3, text="follow-up"), msg("m4", "m3", "assistant", T % 5, text="the latest"),
        msg("m3b", "m2", "human", T % 4, text="a branch")])
    take = cc.convert_conversation(conv, keep_branches=True)["alternate_takes"][0]
    assert take["diverges_after"] == "m2" and take["leaf_uuid"] == "m3b"


# ── L1, L2: the takes keep what the site added, and their names do not depend on the order of the others ─

def test_what_the_site_added_to_a_message_that_lives_only_in_a_take_is_kept_too(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([marked_conversation(CONV_1)]), encoding="utf-8")
    plain = cc.write_export(export, tmp_path / "plain")
    kept = cc.write_export(export, tmp_path / "kept", keep_branches=True)
    side = lambda out: "".join(p.read_text(encoding="utf-8") for p in (out / "outside-the-thread").glob("*.json"))
    assert "SECRET_in_a_take" not in side(tmp_path / "plain") and "SECRET_in_a_take" in side(tmp_path / "kept")
    assert kept["blocks_outside_thread"] == plain["blocks_outside_thread"] + 1


def test_a_take_keeps_its_name_when_another_branch_appears_before_it():
    base = [msg("m1", ROOT, "human", T % 1, text="q"), msg("m2", "m1", "assistant", T % 5, text="the latest"),
            msg("zeta0001", "m1", "assistant", T % 3, text="a branch")]
    older = msg("alpha001", "m1", "assistant", T % 2, text="a branch that came first")
    before = {t["leaf_uuid"]: t["session_id"] for t in cc.convert_conversation(conversation(messages=base), keep_branches=True)["alternate_takes"]}
    after = {t["leaf_uuid"]: t["session_id"] for t in cc.convert_conversation(conversation(messages=base + [older]), keep_branches=True)["alternate_takes"]}
    assert before["zeta0001"] == after["zeta0001"] and len(set(after.values())) == 2


def test_two_branches_whose_ids_start_alike_still_get_two_names():
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="q"), msg("m2", "m1", "assistant", T % 9, text="the latest"),
                                  msg("abcdefgh-1", "m1", "assistant", T % 2, text="one"), msg("abcdefgh-2", "m1", "assistant", T % 3, text="two")])
    ids = [t["session_id"] for t in cc.convert_conversation(conv, keep_branches=True)["alternate_takes"]]
    assert len(ids) == 2 and len(set(ids)) == 2


def test_the_files_of_takes_and_their_index_agree(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([marked_conversation(CONV_1), marked_conversation(CONV_2)]), encoding="utf-8")
    summary = cc.write_export(export, tmp_path / "out", keep_branches=True)
    index = json.loads((tmp_path / "out" / "outside-the-thread" / "alternate-takes.json").read_text(encoding="utf-8"))
    on_disk = sorted(p.name for p in (tmp_path / "out" / "-claude-ai-alternate-takes").glob("*.jsonl"))
    assert sorted(e["file"] for e in index) == on_disk and summary["alternate_takes"] == len(on_disk) == 2


# ── the docs say what the code does ─────────────────────────────────────────

def test_the_readme_says_what_comes_along_what_does_not_and_where_the_names_go():
    readme = (Path(__file__).resolve().parent.parent / "docs" / "SOURCES.md").read_text(encoding="utf-8")
    section = readme[readme.index("Your claude.ai chats"):]
    for needle in ("--keep-branches", "outside-the-thread/conversations.json", "new or empty", "not imported", "citations", "exits with code 3"):
        assert needle in section, needle


# ── L10: a big conversation is not parsed over and over ─────────────────────

def test_one_big_conversation_is_not_parsed_again_for_every_chunk_read(tmp_path, monkeypatch):
    big = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="x" * 3_000_000)])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([big]), encoding="utf-8")
    attempts = []
    real = json.JSONDecoder.raw_decode

    def counting(self, s, idx=0):
        attempts.append(1)
        return real(self, s, idx)

    monkeypatch.setattr(json.JSONDecoder, "raw_decode", counting)
    assert cc.write_export(export, tmp_path / "out", chunk=32 * 1024)["written"] == 1
    assert len(attempts) < 20, len(attempts)  # a chunk-sized step would be about a hundred


def test_an_error_met_while_reading_is_named_never_quoted(tmp_path, capsys, monkeypatch):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")

    def broken(*args, **kwargs):
        raise ValueError("SECRET_text of the export")

    monkeypatch.setattr(cc, "iter_conversations", broken)
    assert cc.main([str(export), str(tmp_path / "a")]) == 2
    first = capsys.readouterr()
    assert cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(tmp_path / "b")]) == 2
    second = capsys.readouterr()
    for printed in (first, second):
        assert "SECRET_" not in printed.out + printed.err and "ValueError" in printed.out + printed.err


# ═══════════════════════════════════════════════════════════════════════════
# The third round: what the second review found. Written before the code, as the others.
# ═══════════════════════════════════════════════════════════════════════════

def texts_of(records):
    out = []
    for r in records:
        c = r["message"]["content"]
        out.append(c if isinstance(c, str) else "".join(b.get("text", "") for b in c if b["type"] == "text"))
    return out


# ── N1: a conversation whose parent links are only partly there loses nothing ─

def test_an_old_conversation_continued_after_the_site_began_to_link_is_kept_whole():
    old = [msg(f"old{i}", None, "human" if i % 2 == 0 else "assistant", T % i, text=f"old {i}") for i in range(6)]
    new = [msg("new6", "old5", "human", T % 6, text="new 6"), msg("new7", "new6", "assistant", T % 7, text="new 7")]
    res = cc.convert_conversation(conversation(messages=old + new), keep_branches=True)
    assert texts_of(res["records"]) == [f"old {i}" for i in range(6)] + ["new 6", "new 7"]
    assert res["counts"]["messages_left_by_branching"] == 0 and res["alternate_takes"] == []
    assert res["counts"]["no_parent_links"] == 1


def test_a_null_parent_in_the_middle_of_a_chain_does_not_cut_it():
    conv = conversation(messages=[msg("a", ROOT, "human", T % 1, text="a"), msg("b", "a", "assistant", T % 2, text="b"),
                                  msg("c", None, "human", T % 3, text="c"), msg("d", "c", "assistant", T % 4, text="d")])
    res = cc.convert_conversation(conv, keep_branches=True)
    assert texts_of(res["records"]) == ["a", "b", "c", "d"] and res["alternate_takes"] == []


def test_a_parent_that_points_at_nothing_in_the_middle_of_a_chain_does_not_cut_it():
    conv = conversation(messages=[msg("a", ROOT, "human", T % 1, text="a"), msg("b", "a", "assistant", T % 2, text="b"),
                                  msg("c", "gone-from-the-export", "human", T % 3, text="c"), msg("d", "c", "assistant", T % 4, text="d")])
    assert texts_of(cc.convert_conversation(conv)["records"]) == ["a", "b", "c", "d"]


def test_a_message_that_is_its_own_parent_is_not_lost():
    conv = conversation(messages=[msg("a", ROOT, "human", T % 1, text="a"), msg("b", "a", "assistant", T % 2, text="b"),
                                  msg("c", "c", "human", T % 3, text="c"), msg("d", "c", "assistant", T % 4, text="d")])
    res = cc.convert_conversation(conv, keep_branches=True)
    assert texts_of(res["records"]) == ["a", "b", "c", "d"] and res["alternate_takes"] == []


def test_messages_that_are_each_other_s_parents_do_not_crash_and_are_not_lost():
    conv = conversation(messages=[msg("a", "b", "human", T % 1, text="a"), msg("b", "a", "assistant", T % 2, text="b")])
    res = cc.convert_conversation(conv, keep_branches=True)
    assert sorted(texts_of(res["records"])) == ["a", "b"] and res["alternate_takes"] == []


def test_the_first_messages_of_edits_that_share_the_site_s_root_marker_are_still_branches():
    conv = conversation(messages=[msg("a1", ROOT, "human", T % 1, text="first try"), msg("a2", ROOT, "human", T % 5, text="second try"),
                                  msg("b2", "a2", "assistant", T % 6, text="answer")])
    res = cc.convert_conversation(conv, keep_branches=True)
    assert texts_of(res["records"]) == ["second try", "answer"]
    assert [texts_of(t["records"]) for t in res["alternate_takes"]] == [["first try"]]
    assert res["counts"]["no_parent_links"] == 0


# ── N5: nothing is dated 1970 and nothing moves ─────────────────────────────

def test_an_undated_message_keeps_its_place_and_takes_its_neighbours_date():
    undated = msg("m2", None, "assistant", None, text="an answer with no date")
    undated["created_at"] = None
    conv = conversation(messages=[msg("m1", None, "human", T % 1, text="q"), undated, msg("m3", None, "human", T % 3, text="more")])
    res = cc.convert_conversation(conv)
    assert texts_of(res["records"]) == ["q", "an answer with no date", "more"]
    assert [r["timestamp"] for r in res["records"]] == ["2026-03-01T10:00:01.000Z"] * 2 + ["2026-03-01T10:00:03.000Z"]


def test_a_first_message_with_no_date_is_dated_from_its_conversation_not_from_1970():
    first = msg("m1", ROOT, "human", None, text="q")
    first["created_at"] = None
    res = cc.convert_conversation(conversation(messages=[first, msg("m2", "m1", "assistant", T % 5, text="a")]))
    assert res["records"][0]["timestamp"] == "2026-03-01T10:00:00.000Z" and "1970" not in json.dumps(res["records"])


# ── N3: half an emoji anywhere, not only in a transcript ────────────────────

def test_half_an_emoji_in_a_name_an_injected_block_or_an_id_stops_nothing(tmp_path, capsys):
    broken = conversation(uuid="c0000009-aaaa-4bbb-8ccc-000000000009", name="a name \ud83d cut", messages=[
        msg("m1", ROOT, "human", T % 1, text="q"),
        msg("m2", "m1", "assistant", T % 2, content=[{"type": "injected_prompt_block", "prompt": "added \ud83d cut"}, text_block("a", T % 2)]),
        msg("m3\ud83d", "m1", "assistant", T % 1, text="a branch"),
    ])
    fine = conversation(uuid=CONV_2, messages=[msg("g1", ROOT, "human", T % 1, text="hello")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([broken, fine]), encoding="utf-8")
    assert cc.main([str(export), str(tmp_path / "out"), "--keep-branches"]) == 0
    printed = capsys.readouterr()
    assert "Traceback" not in printed.out + printed.err and "STOPPED" not in printed.out
    index = json.loads((tmp_path / "out" / "outside-the-thread" / "conversations.json").read_text(encoding="utf-8"))
    assert len(index) == 2 and "�" in index[0]["name"]


def test_half_an_emoji_in_a_conversation_id_is_repaired_not_fatal(tmp_path):
    conv = conversation(uuid="id-\ud83d-cut", messages=[msg("m1", ROOT, "human", T % 1, text="q")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([conv]), encoding="utf-8")
    summary = cc.write_export(export, tmp_path / "out", keep_branches=True)
    assert summary["written"] == 1 and not summary["failed"] and not summary["stopped"]


def test_two_call_ids_that_differ_only_by_half_an_emoji_do_not_collide():
    res = cc.convert_conversation(thread_of([tu("A\ud83d"), tr("A\ud83d", "R1"), tu("A\ud83e"), tr("A\ud83e", "R2")]))
    assert_pairing_invariants([json.loads(cc._line(r)) for r in res["records"]])
    assert len(blocks_of(res["records"], "tool_result")) == 2 and res["counts"]["stray_tool_results"] == 0


# ── N6: an id made up by the converter never meets one of the export ────────

def test_an_export_id_equal_to_one_the_converter_would_make_up_does_not_collide():
    taken = "toolu_" + uuid_module.uuid5(cc.NAMESPACE, f"{CONV_1}:tool:1").hex[:24]
    for blocks in ([tu(taken), tr(taken), tu(None), tr(None, "R2")], [tu(None), tr(None, "R1"), tu(taken), tr(taken, "R2")]):
        res = cc.convert_conversation(thread_of(blocks))
        assert_pairing_invariants(res["records"])


import uuid as uuid_module  # noqa: E402


# ── N7, N4: the printed counts are the counts of what was written ───────────

def test_a_conversation_found_twice_is_counted_once_in_every_total(tmp_path):
    folder = tmp_path / "export"
    folder.mkdir()
    (folder / "conversations.json").write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    with zipfile.ZipFile(folder / "conversations-000.zip", "w") as z:
        z.writestr("conversations.json", json.dumps([a_rich_conversation()]))
    summary = cc.write_export(folder, tmp_path / "out")
    assert summary["messages_total"] == 4 and summary["messages_in_thread"] == 4 and summary["blocks"]["thinking"] == 1


def test_the_printed_totals_and_the_counts_of_unlinked_and_empty_messages_are_pinned(tmp_path, capsys):
    unlinked = conversation(uuid=CONV_2, messages=[msg("u1", None, "human", T % 1, text="q"), msg("u2", None, "assistant", T % 2, text="a"),
                                                   msg("u3", None, "human", T % 3, text="")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation(), unlinked]), encoding="utf-8")
    assert cc.main([str(export), str(tmp_path / "out")]) == 0
    printed = capsys.readouterr().out
    assert "messages: 7 in the thread, 0 left out by branching, of 7" in printed
    assert "in the order of the export: 1" in printed and "empty messages: 1" in printed


def test_a_write_that_fails_is_blamed_on_the_output_and_the_counts_match_the_disk(tmp_path, capsys, monkeypatch):
    convs = [conversation(uuid=f"c000000{i}-aaaa-4bbb-8ccc-00000000000{i}", messages=[msg(f"m{i}", ROOT, "human", T % 1, text=f"hello {i}")]) for i in range(1, 4)]
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(convs), encoding="utf-8")
    real, calls = cc._write_whole, []

    def failing(path, text):
        calls.append(path)
        if str(path).endswith(".jsonl") and sum(1 for c in calls if str(c).endswith(".jsonl")) >= 2:
            raise PermissionError(13, "Permission denied")
        return real(path, text)

    monkeypatch.setattr(cc, "_write_whole", failing)
    code = cc.main([str(export), str(tmp_path / "out")])
    printed = capsys.readouterr()
    assert code == 3 and "could not write" in printed.out and "cut or damaged" not in printed.out
    on_disk = [p for p in (tmp_path / "out" / "-claude-ai").glob("*.jsonl")]
    assert len(on_disk) == 1 and "transcripts written: 1" in printed.out and "turns written: 1" in printed.out
    assert "Traceback" not in printed.out + printed.err


def test_a_full_disk_still_ends_with_counts_and_a_plain_message(tmp_path, capsys, monkeypatch):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")

    def full(path, text):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(cc, "_write_whole", full)
    code = cc.main([str(export), str(tmp_path / "out")])
    printed = capsys.readouterr()
    assert code == 3 and "could not write" in printed.out and "conversations read: 1" in printed.out
    assert "Traceback" not in printed.out + printed.err


# ── N8, N9 ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("first,second", [("AbCd", "abcd"), ("abcd", "AbCd")])
def test_ids_that_differ_only_in_case_get_two_different_files_even_on_a_case_blind_disk(first, second, tmp_path):
    a = conversation(uuid=first, messages=[msg("a1", ROOT, "human", T % 1, text="ALPHA")])
    b = conversation(uuid=second, messages=[msg("b1", ROOT, "human", T % 1, text="BETA")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a, b]), encoding="utf-8")
    summary = cc.write_export(export, tmp_path / "out")
    names = [p.name.lower() for p in (tmp_path / "out" / "-claude-ai").glob("*.jsonl")]
    assert summary["written"] == 2 and len(set(names)) == 2


def test_a_conversation_whose_thread_is_empty_but_has_a_take_is_not_reported_as_nothing_written(tmp_path, capsys):
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text=""), msg("m2", "m1", "assistant", T % 2, text="an answer that lives in a take"),
                                  msg("m3", "m1", "assistant", T % 9, content=[], text="")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([conv]), encoding="utf-8")
    assert cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(tmp_path / "out"), "--keep-branches"]) == 0
    printed = capsys.readouterr().out
    assert "nothing was written" not in printed
    assert len(list((tmp_path / "out" / "-claude-ai-alternate-takes").glob("*.jsonl"))) == 1
    index = json.loads((tmp_path / "out" / "outside-the-thread" / "conversations.json").read_text(encoding="utf-8"))
    assert [e["conversation_uuid"] for e in index] == [CONV_1] and index[0]["file"] is None


def test_a_conversation_with_nothing_to_import_has_no_entry_in_the_names_index(tmp_path):
    empty = conversation(uuid=CONV_2, name="SECRET_empty", messages=[msg("e1", ROOT, "human", T % 1, text="")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation(), empty]), encoding="utf-8")
    cc.write_export(export, tmp_path / "out")
    index = json.loads((tmp_path / "out" / "outside-the-thread" / "conversations.json").read_text(encoding="utf-8"))
    assert [e["conversation_uuid"] for e in index] == [CONV_1]


# ── N2: a later export is converted into the same folder, and the import skips what it has ─

def test_a_folder_that_an_earlier_run_made_can_be_converted_into_again(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    out = tmp_path / "out"
    assert cc.write_export(export, out)["written"] == 1
    later = conversation(uuid=CONV_2, messages=[msg("n1", ROOT, "human", T % 1, text="a later chat")])
    export.write_text(json.dumps([a_rich_conversation(), later]), encoding="utf-8")
    assert cc.write_export(export, out)["written"] == 2
    assert len(files_written(out)) == 2
    assert not [p for p in out.rglob("*") if p.name.startswith(".part-")]


def test_a_folder_with_only_a_finder_file_in_it_counts_as_empty(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    (out / ".DS_Store").write_bytes(b"\x00")
    assert cc.write_export(export, out)["written"] == 1


def test_a_later_export_converted_into_the_same_folder_does_not_duplicate_the_chats_in_hermes(tmp_path, monkeypatch):
    pytest.importorskip("hermes_state")
    (tmp_path / "h").mkdir()
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "h"))
    monkeypatch.setenv("HOME", str(tmp_path))
    engine = pytest.importorskip("saveself_core.importer.valxos_saveself_import")
    db = engine.SessionDB(db_path=tmp_path / "work.db")
    export, out = tmp_path / "conversations.json", tmp_path / "out"
    try:
        export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
        cc.write_export(export, out)
        for p in sorted((out / "-claude-ai").glob("*.jsonl")):
            assert engine.import_one_transcript(db, p, "first")["status"] == "imported"
        later = conversation(uuid=CONV_2, messages=[msg("n1", ROOT, "human", T % 1, text="a later chat")])
        export.write_text(json.dumps([a_rich_conversation(), later]), encoding="utf-8")
        cc.write_export(export, out)
        statuses = [engine.import_one_transcript(db, p, "second")["status"] for p in sorted((out / "-claude-ai").glob("*.jsonl"))]
        assert sorted(statuses) == ["imported", "skipped_already_imported"]
        assert db._conn.execute("select count(*) from sessions").fetchone()[0] == 2
    finally:
        db.close()


# ── N10: the takes are built and written one at a time ──────────────────────

def test_the_takes_are_built_and_written_one_after_the_other(tmp_path, monkeypatch):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_conversation_with_two_abandoned_branches()]), encoding="utf-8")
    events = []
    real_build, real_write = cc._records_for_thread, cc._write_whole

    def build(thread, session_id, counts, outside_thread=None, default_ts=None):
        events.append(("build", session_id))
        return real_build(thread, session_id, counts, outside_thread, default_ts)

    def write(path, text):
        events.append(("write", Path(path).name))
        return real_write(path, text)

    monkeypatch.setattr(cc, "_records_for_thread", build)
    monkeypatch.setattr(cc, "_write_whole", write)
    cc.write_export(export, tmp_path / "out", keep_branches=True)
    takes = [e for e in events if "-alt-" in e[1]]
    assert [kind for kind, _ in takes] == ["build", "write", "build", "write"]


# ── what the second review's mutants would have let through ─────────────────

def test_a_take_is_named_with_eight_characters_of_its_leaf():
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="q"), msg("m2", "m1", "assistant", T % 9, text="latest"),
                                  msg("abcdefgh1234", "m1", "assistant", T % 2, text="a branch")])
    assert cc.convert_conversation(conv, keep_branches=True)["alternate_takes"][0]["session_id"].endswith("-alt-abcdefgh")


def test_what_the_site_added_to_a_message_shared_with_a_take_is_kept_once():
    conv = conversation(messages=[
        msg("m1", ROOT, "human", T % 1, text="q"),
        msg("m2", "m1", "assistant", T % 2, content=[{"type": "injected_prompt_block", "prompt": "SHARED-ONE"}, text_block("a", T % 2)]),
        msg("m3", "m2", "human", T % 3, text="go on"), msg("m4", "m3", "assistant", T % 9, text="latest"),
        msg("m3b", "m2", "human", T % 4, text="a branch")])
    res = cc.convert_conversation(conv, keep_branches=True)
    assert [i["prompt"] for i in res["outside_thread"]] == ["SHARED-ONE"]


def test_three_different_conversations_sharing_one_id_all_stay(tmp_path):
    convs = [conversation(uuid=CONV_1, messages=[msg(f"x{i}", ROOT, "human", T % 1, text=f"VERSION-{i}")]) for i in range(3)]
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(convs), encoding="utf-8")
    summary = cc.write_export(export, tmp_path / "out")
    files = files_written(tmp_path / "out")
    assert summary["written"] == 3 == len(files)
    assert sorted(w for p in files for w in ("VERSION-0", "VERSION-1", "VERSION-2") if w in p.read_text(encoding="utf-8")) == ["VERSION-0", "VERSION-1", "VERSION-2"]


def test_two_conversations_that_differ_only_by_their_update_date_are_both_kept(tmp_path):
    a = conversation(uuid=CONV_1, messages=[msg("m1", ROOT, "human", T % 1, text="same")])
    b = dict(a, updated_at="2026-04-01T00:00:00.000000+00:00")
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a, b]), encoding="utf-8")
    assert cc.write_export(export, tmp_path / "out")["written"] == 2


def test_a_call_marked_failed_with_the_word_true_is_failed():
    res = cc.convert_conversation(thread_of([tu("A"), tr("A", "bad", is_error="true")]))
    assert blocks_of(res["records"], "tool_result")[0].get("is_error") is True


def test_the_output_folder_is_not_created_when_the_export_cannot_be_read(tmp_path):
    export = tmp_path / "conversations-000.zip"
    export.write_bytes(b"not a zip")
    out = tmp_path / "out"
    assert cc.main([str(export), str(out)]) == 2 and not out.exists()
    export2 = tmp_path / "empty.json"
    export2.write_text("[]", encoding="utf-8")
    assert cc.main([str(export2), str(out)]) == 2 and not out.exists()


def test_the_names_line_is_not_printed_when_no_names_file_was_written(tmp_path, capsys):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    assert cc.main([str(export), str(tmp_path / "out"), "--uuid", "nothing-starts-like-this"]) == 0
    assert "outside-the-thread/conversations.json" not in capsys.readouterr().out


def test_the_changelog_and_the_readme_say_what_the_converter_now_does():
    root = Path(__file__).resolve().parent.parent
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = changelog[changelog.index("## 0.2.0"):]
    unreleased = unreleased[:unreleased.index("\n## ", 5)] if "\n## " in unreleased[5:] else unreleased
    for needle in ("conversations.json", "exit code 3", "new or empty", "parent links"):
        assert needle in unreleased, needle
    readme = (root / "docs" / "SOURCES.md").read_text(encoding="utf-8")
    section = readme[readme.index("Your claude.ai chats"):]
    for needle in ("later export", "several zips", "in the order of the export"):
        assert needle in section, needle
    assert "are counted" not in section.split("citations")[1].split(".")[0]


def test_an_empty_conversation_is_counted_as_empty_even_when_takes_are_asked_for(tmp_path):
    empty = conversation(uuid=CONV_2, messages=[msg("e1", ROOT, "human", T % 1, text="")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation(), empty]), encoding="utf-8")
    summary = cc.write_export(export, tmp_path / "out", keep_branches=True)
    assert summary["empty"] == 1 and summary["written"] == 1
    index = json.loads((tmp_path / "out" / "outside-the-thread" / "conversations.json").read_text(encoding="utf-8"))
    assert [e["conversation_uuid"] for e in index] == [CONV_1]


def test_a_write_that_fails_on_a_take_stops_the_run_and_says_so(tmp_path, capsys, monkeypatch):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_conversation_with_two_abandoned_branches()]), encoding="utf-8")
    real = cc._write_whole

    def failing(path, text):
        if "-alt-" in Path(path).name:
            raise OSError(28, "No space left on device")
        return real(path, text)

    monkeypatch.setattr(cc, "_write_whole", failing)
    code = cc.main([str(export), str(tmp_path / "out"), "--keep-branches"])
    printed = capsys.readouterr()
    assert code == 3 and "could not write" in printed.out and "alternate takes written: 0" in printed.out


# ═══════════════════════════════════════════════════════════════════════════
# The fourth round: what the third review found (the re-export path above all).
# ═══════════════════════════════════════════════════════════════════════════

def names_index(out):
    return json.loads((Path(out) / "outside-the-thread" / "conversations.json").read_text(encoding="utf-8"))


def takes_index(out):
    return json.loads((Path(out) / "outside-the-thread" / "alternate-takes.json").read_text(encoding="utf-8"))


def three_conversations():
    return [conversation(uuid=f"{n}0000000-aaaa-4bbb-8ccc-00000000000{n}", name=f"chat {n}",
                         messages=[msg(f"m{n}", ROOT, "human", T % 1, text=f"hello {n}")]) for n in (1, 2, 3)]


def test_converting_only_one_conversation_into_a_folder_keeps_the_names_of_the_others(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(three_conversations()), encoding="utf-8")
    out = tmp_path / "out"
    cc.write_export(export, out)
    assert len(names_index(out)) == 3
    cc.write_export(export, out, uuids=["30000000"])
    assert sorted(e["name"] for e in names_index(out)) == ["chat 1", "chat 2", "chat 3"]


def test_a_name_whose_transcript_is_gone_from_the_folder_is_dropped_from_the_index(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps(three_conversations()), encoding="utf-8")
    out = tmp_path / "out"
    cc.write_export(export, out)
    (out / "-claude-ai" / "10000000-aaaa-4bbb-8ccc-000000000001.jsonl").unlink()
    cc.write_export(export, out, uuids=["30000000"])
    assert sorted(e["name"] for e in names_index(out)) == ["chat 2", "chat 3"]


def test_a_later_export_where_you_went_back_to_an_older_branch_lists_every_take_that_is_on_disk(tmp_path):
    first = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="question"), msg("m2", "m1", "assistant", T % 2, text="OLD answer"),
                                   msg("m3", "m1", "assistant", T % 3, text="NEW answer")])
    second = conversation(messages=first["chat_messages"] + [msg("m4", "m2", "human", T % 9, text="and on from the old one")])
    export = tmp_path / "conversations.json"
    out = tmp_path / "out"
    export.write_text(json.dumps([first]), encoding="utf-8")
    cc.write_export(export, out, keep_branches=True)
    export.write_text(json.dumps([second]), encoding="utf-8")
    cc.write_export(export, out, keep_branches=True)
    on_disk = sorted(p.name for p in (out / "-claude-ai-alternate-takes").glob("*.jsonl"))
    assert len(on_disk) == 2 and sorted(e["file"] for e in takes_index(out)) == on_disk


def test_an_export_that_cannot_be_opened_is_not_called_empty(tmp_path, capsys):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    os.chmod(export, 0o000)
    try:
        code = cc.main([str(export), str(tmp_path / "out")])
        printed = capsys.readouterr()
        door = cli.main(["convert", "--from", "claude-ai", str(export), "--out", str(tmp_path / "out2")])
        printed2 = capsys.readouterr()
    finally:
        os.chmod(export, 0o600)
    if os.geteuid() == 0:
        pytest.skip("root reads anything")
    assert code == 2 and door == 2
    for p in (printed, printed2):
        assert "no conversation found" not in p.out + p.err and "PermissionError" in p.out + p.err


def failing_write_on(monkeypatch, marker):
    real, state = cc._write_whole, {"seen": 0}

    def failing(path, text):
        if marker in Path(path).name:
            state["seen"] += 1
            if state["seen"] >= 2:
                raise OSError(28, "No space left on device")
        return real(path, text)

    monkeypatch.setattr(cc, "_write_whole", failing)


def test_a_write_that_fails_on_the_second_take_leaves_counts_and_names_that_match_the_disk(tmp_path, capsys, monkeypatch):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_conversation_with_two_abandoned_branches()]), encoding="utf-8")
    failing_write_on(monkeypatch, "-alt-")
    code = cc.main([str(export), str(tmp_path / "out"), "--keep-branches"])
    printed = capsys.readouterr().out
    out = tmp_path / "out"
    assert code == 3 and "could not write" in printed
    assert len(files_written(out)) == 1 and len(list((out / "-claude-ai-alternate-takes").glob("*.jsonl"))) == 1
    assert "transcripts written: 1" in printed and "alternate takes written: 1" in printed and "of 6" in printed
    assert [e["conversation_uuid"] for e in names_index(out)] == [CONV_1]
    assert len(takes_index(out)) == 1


def test_a_write_that_fails_on_the_side_file_still_counts_and_names_the_transcript_already_written(tmp_path, capsys, monkeypatch):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    real = cc._write_whole

    def failing(path, text):
        if Path(path).parent.name == "outside-the-thread" and Path(path).name != "conversations.json":
            raise OSError(28, "No space left on device")
        return real(path, text)

    monkeypatch.setattr(cc, "_write_whole", failing)
    code = cc.main([str(export), str(tmp_path / "out")])
    printed = capsys.readouterr().out
    assert code == 3 and "could not write" in printed and "transcripts written: 1" in printed and "of 4" in printed
    assert [e["conversation_uuid"] for e in names_index(tmp_path / "out")] == [CONV_1]


def test_a_take_that_cannot_be_built_is_counted_apart_and_the_next_take_is_still_tried(tmp_path, capsys, monkeypatch):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_conversation_with_two_abandoned_branches()]), encoding="utf-8")
    real = cc._records_for_thread

    def build(thread, session_id, counts, outside_thread=None, default_ts=None):
        if session_id.endswith("-alt-m2b"):
            raise KeyError("SECRET_k")
        return real(thread, session_id, counts, outside_thread, default_ts)

    monkeypatch.setattr(cc, "_records_for_thread", build)
    code = cc.main([str(export), str(tmp_path / "out"), "--keep-branches"])
    printed = capsys.readouterr()
    assert "alternate takes written: 1" in printed.out and "could not be built: 1" in printed.out
    assert "skipped: 1" not in printed.out and "SECRET_k" not in printed.out + printed.err
    assert code == 3 and len(files_written(tmp_path / "out")) == 1


def test_a_conversation_where_every_message_carries_the_root_marker_is_kept_whole():
    conv = conversation(messages=[msg(f"r{i}", ROOT, "human" if i % 2 == 0 else "assistant", T % i, text=f"line {i}") for i in range(4)])
    res = cc.convert_conversation(conv, keep_branches=True)
    assert texts_of(res["records"]) == [f"line {i}" for i in range(4)] and res["alternate_takes"] == []
    assert res["counts"]["no_parent_links"] == 1


def test_take_names_that_differ_only_in_case_stay_two_files_on_a_case_blind_disk():
    conv = conversation(messages=[msg("m1", ROOT, "human", T % 1, text="q"), msg("m2", "m1", "assistant", T % 9, text="latest"),
                                  msg("abcdefgh-1", "m1", "assistant", T % 2, text="one"), msg("AbCdEfGh-2", "m1", "assistant", T % 3, text="two")])
    names = [t["tag"].lower() for t in cc.convert_conversation(conv, keep_branches=True)["alternate_takes"]]
    assert len(names) == 2 and len(set(names)) == 2


def test_a_take_dates_an_undated_first_message_from_its_conversation_not_from_1970():
    first = msg("m1", ROOT, "human", None, text="q")
    first["created_at"] = None
    conv = conversation(messages=[first, msg("m2", "m1", "assistant", T % 9, text="latest"), msg("m3", "m1", "assistant", T % 3, text="a branch")])
    take = cc.convert_conversation(conv, keep_branches=True)["alternate_takes"][0]
    assert take["records"][0]["timestamp"] == "2026-03-01T10:00:00.000Z"


def test_a_conversation_with_nothing_in_it_does_not_reserve_the_file_name_of_the_next(tmp_path):
    empty = conversation(uuid=CONV_1, messages=[msg("e1", ROOT, "human", T % 1, text="")])
    real = conversation(uuid=CONV_1, messages=[msg("r1", ROOT, "human", T % 1, text="something")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([empty, real]), encoding="utf-8")
    cc.write_export(export, tmp_path / "out")
    assert [p.name for p in files_written(tmp_path / "out")] == [f"{CONV_1}.jsonl"]


def test_a_marker_that_is_not_a_file_does_not_make_a_folder_ours(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_rich_conversation()]), encoding="utf-8")
    out = tmp_path / "out"
    (out / ".saveself-convert").mkdir(parents=True)
    (out / "something-else.txt").write_text("not ours", encoding="utf-8")
    assert cc.main([str(export), str(out)]) == 2


def test_a_folder_named_conversations_json_in_the_export_folder_is_not_taken_for_the_file(tmp_path):
    folder = tmp_path / "export"
    (folder / "conversations.json").mkdir(parents=True)
    with zipfile.ZipFile(folder / "conversations-000.zip", "w") as z:
        z.writestr("conversations.json", json.dumps([a_rich_conversation()]))
    assert cc.write_export(folder, tmp_path / "out")["written"] == 1


def test_the_help_the_docstring_and_the_readme_tell_the_rule_of_the_output_folder_and_the_limit_of_a_later_export(tmp_path):
    assert "earlier convert" in cc.__doc__
    parser_help = []
    import argparse
    original = argparse.ArgumentParser.add_argument

    def spy(self, *args, **kwargs):
        parser_help.append(kwargs.get("help", ""))
        return original(self, *args, **kwargs)

    argparse.ArgumentParser.add_argument = spy
    try:
        with pytest.raises(SystemExit):
            cc.main(["--help"])
    finally:
        argparse.ArgumentParser.add_argument = original
    assert any("earlier convert" in h for h in parser_help)
    readme = (Path(__file__).resolve().parent.parent / "docs" / "SOURCES.md").read_text(encoding="utf-8")
    assert "a branch you already have" in readme[readme.index("Your claude.ai chats"):]


def test_a_take_whose_file_is_gone_from_the_folder_is_dropped_from_the_takes_index(tmp_path):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_conversation_with_two_abandoned_branches()]), encoding="utf-8")
    out = tmp_path / "out"
    cc.write_export(export, out, keep_branches=True)
    next((out / "-claude-ai-alternate-takes").glob("*-alt-m2b.jsonl")).unlink()
    other = conversation(uuid=CONV_2, messages=[msg("x1", ROOT, "human", T % 1, text="q"), msg("x2", "x1", "assistant", T % 2, text="a"),
                                                msg("x3", "x1", "assistant", T % 3, text="b")])
    export.write_text(json.dumps([other]), encoding="utf-8")
    cc.write_export(export, out, keep_branches=True)
    assert sorted(e["file"] for e in takes_index(out)) == sorted(p.name for p in (out / "-claude-ai-alternate-takes").glob("*.jsonl"))
    assert len(takes_index(out)) == 2


def test_the_messages_that_live_only_in_takes_are_counted_in_the_total_and_printed(tmp_path, capsys):
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([a_conversation_with_two_abandoned_branches()]), encoding="utf-8")
    summary = cc.write_export(export, tmp_path / "out", keep_branches=True)
    assert summary["kept_as_alternate_takes"] == 3
    assert cc.main([str(export), str(tmp_path / "out2"), "--keep-branches"]) == 0
    assert "messages that live only in them: 3" in capsys.readouterr().out


def test_messages_that_only_point_at_each_other_after_a_good_start_are_not_silently_lost():
    conv = conversation(messages=[msg("y1", ROOT, "human", T % 1, text="y one"), msg("y2", "y3", "assistant", T % 2, text="y two"),
                                  msg("y3", "y2", "human", T % 3, text="y three")])
    plain = cc.convert_conversation(conv)
    assert plain["counts"]["messages_left_by_branching"] == 2  # counted, as every message left out is
    kept = cc.convert_conversation(conv, keep_branches=True)
    assert texts_of(kept["records"]) == ["y one"]
    assert len(kept["alternate_takes"]) == 1 and sorted(texts_of(kept["alternate_takes"][0]["records"])) == ["y three", "y two"]
    assert kept["counts"]["kept_as_alternate_takes"] == 2


def test_every_record_keeps_the_identity_of_the_message_it_came_from(tmp_path):
    conv = conversation(uuid=CONV_1, messages=[msg("m1", ROOT, "human", T % 1, text="hello")])
    export = tmp_path / "conversations.json"
    export.write_text(json.dumps([conv]), encoding="utf-8")
    assert cc.main([str(export), str(tmp_path / "out")]) == 0
    (line,) = (tmp_path / "out" / "-claude-ai" / f"{CONV_1}.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(line)["saveself"] == {"from": "claude-ai", "id": "m1"}


def test_a_conversations_file_cut_between_two_conversations_is_said(tmp_path, capsys):
    one = conversation(uuid=CONV_1, messages=[msg("m1", ROOT, "human", T % 1, text="hello")])
    export = tmp_path / "conversations.json"
    export.write_text("[" + json.dumps(one) + ",", encoding="utf-8")
    assert cc.main([str(export), str(tmp_path / "out")]) == 3
    assert "STOPPED early" in capsys.readouterr().out
