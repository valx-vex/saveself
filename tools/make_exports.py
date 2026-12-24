"""Invented exports for the round trip: a ChatGPT one and a claude.ai one, small and nasty. Usage: make_exports.py <folder>

Nobody ever said any of this. The words are chosen to break a careless reader: spaces at both ends, blank lines, tabs,
a Unicode line separator, an emoji, Markdown fences, HTML, a very long line, twice the same message, two messages in a
row from the same side, a date with microseconds.
"""
import json
import sys
import zipfile
from pathlib import Path

NASTY = ["  two spaces before, two after  ", "line one\n\n\nline four\n", "tab\there separator\x85nel", "🏮 lantern, 鍵, žltý kôň",
         "```python\nprint('fence')\n```\nand ```` four ````", "<script>alert('no')</script> & <b>bold</b> &amp;",
         "# not a title\n---\n<details>", "x" * 5000, "again", "again", "[tool error]\nquoted by a person",
         "a line from Windows\r\nand the next", "&#13; &lt;written by hand&gt;",
         "This session is being continued from a previous conversation, says a person."]
START = 1_748_160_000.123456


def chatgpt():
    conversations = []
    for c in range(3):
        nodes, parent = {"root": {"id": "root", "message": None, "parent": None, "children": []}}, "root"
        for i, words in enumerate(NASTY if c < 2 else ["only me, twice", "and again"]):
            key, side = f"c{c}-m{i}", "user" if c == 2 or i % 2 == 0 else "assistant"
            nodes[key] = {"id": key, "parent": parent, "children": [], "message": {
                "id": key, "author": {"role": side}, "create_time": START + c * 86400 + i * 61.5,
                "content": {"content_type": "text", "parts": [words]}, "metadata": {"model_slug": "gpt-4o"}}}
            nodes[parent]["children"].append(key)
            parent = key
        conversations.append({"conversation_id": f"11111111-aaaa-4bbb-8ccc-00000000000{c}", "title": f"Invented <{c}> & co",
                              "create_time": START + c * 86400, "update_time": START + c * 86400 + 999,
                              "current_node": parent, "mapping": nodes})
    return conversations


def claude_ai():
    messages, parent = [], "00000000-0000-4000-8000-000000000000"
    for i, words in enumerate(NASTY):
        me = f"22222222-aaaa-4bbb-8ccc-{i:012d}"
        side = "human" if i % 2 == 0 else "assistant"
        blocks = [{"type": "text", "text": words}]
        if i == 3:
            blocks = [{"type": "thinking", "thinking": "a thought\n\nin two parts"},
                      {"type": "tool_use", "id": "toolu_invented_1", "name": "search", "input": {"q": "käse", "n": 3}},
                      {"type": "tool_result", "tool_use_id": "toolu_invented_1", "content": [{"type": "text", "text": "found\nit"}]},
                      {"type": "text", "text": words}]
        messages.append({"uuid": me, "parent_message_uuid": parent, "sender": side, "text": words if side == "human" else "",
                         "content": blocks, "created_at": f"2025-06-0{1 + i // 6}T10:{i:02d}:00.654321Z", "attachments": [], "files": []})
        parent = me
    return [{"uuid": "33333333-aaaa-4bbb-8ccc-000000000001", "name": "Invented, from the other site", "summary": "",
             "created_at": "2025-06-01T10:00:00Z", "updated_at": "2025-06-02T10:00:00Z", "chat_messages": messages}]


def main(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, made in (("chatgpt.zip", chatgpt()), ("claude-ai.zip", claude_ai())):
        with zipfile.ZipFile(folder / name, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("conversations.json", json.dumps(made, ensure_ascii=False))
    print(folder)


if __name__ == "__main__":
    main(sys.argv[1])
