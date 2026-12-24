"""The way out: from a folder of transcripts to Claude Code, or to plain files anybody can read without us.

Nothing is ever overwritten that SAVESELF did not write itself, nothing is sent anywhere, and what is written is read
back and compared with where it came from: the same words, the same order, the same dates. Prints counts, never a word.
"""
from __future__ import annotations

import base64
import collections
import hashlib
import html
import json
import os
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import from_hermes, transcripts as t
from .proof import compare, fingerprint

KEPT_RECORDS = ("user", "assistant", "system", "attachment", "summary", "custom-title", "ai-title")
CLAUDE_VERSION = "2.1.0"  # a transcript names the version that wrote it; ours says only that it is of this family
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _checked(before: List[Any], after: List[Any], result: Dict[str, Any]) -> bool:
    """The written conversation against the one it came from."""
    differences = compare(before, after)
    if differences:
        result["different"] += 1
        return False
    result["messages checked"] += len(before)
    return True


# ── to Claude Code ─────────────────────────────────────────────────────────

def project_folder(claude_home: Path, project: Path) -> Path:
    """Where Claude Code keeps the conversations of a folder: its path, with a dash for all but letters and digits."""
    name = re.sub(r"[^A-Za-z0-9]", "-", str(project))
    if len(name) > 200:
        raise t.PlainError("the path of that project folder is too long for Claude Code: choose a shorter one")
    return Path(claude_home) / "projects" / name


def session_uuid(source_dir: str, session_id: str) -> str:
    """Claude Code resumes a conversation by a UUID: the id it has when it is one, or one made from it, always the same."""
    return session_id if _UUID.fullmatch(session_id) else str(uuid.uuid5(t.NAMESPACE, f"{source_dir}/{session_id}"))


def _for_claude_code(path: Path, session: str, project: str, title: str, counts: collections.Counter) -> str:
    lines, titled = [], False
    for record in t.records(path, counts):
        kind = record.get("type")
        if kind not in KEPT_RECORDS:
            counts["records of the program itself, not carried"] += 1
            continue
        record = dict(record)
        if "sessionId" in record or kind in ("user", "assistant", "system", "attachment"):
            record["sessionId"] = session
        if kind in ("user", "assistant", "system", "attachment"):
            record["cwd"] = project
            record.setdefault("userType", "external")
            record.setdefault("version", CLAUDE_VERSION)
            for machine in ("gitBranch", "slug", "session_id", "requestId"):
                record.pop(machine, None)
        titled = titled or kind == "custom-title"
        lines.append(t.line_of(record))
    if title and not titled:
        lines.append(t.line_of({"type": "custom-title", "customTitle": title, "sessionId": session}))
    return "".join(lines)


def to_claude_code(source: Path, claude_home: Path, project: Path) -> Dict[str, Any]:
    """Put every conversation of *source* where ``claude --resume`` finds it from the folder *project*."""
    source, claude_home = Path(source), Path(claude_home).expanduser()
    project = Path(os.path.realpath(Path(project).expanduser()))
    found, index = t.conversations(source), t.index_of(source)
    result: Dict[str, Any] = collections.Counter()
    counts: collections.Counter = collections.Counter()
    failed: collections.Counter = collections.Counter()
    there: List[Dict[str, str]] = []
    place = project_folder(claude_home, project)
    if not found:
        raise t.PlainError("no conversation in that folder")
    if place.is_dir() and place.resolve() in {p.parent.resolve() for p in found}:
        raise t.PlainError("these conversations already are in that project of Claude Code")
    for path in found:
        try:
            before = fingerprint(path)
            if not before:
                result["empty"] += 1
                continue
            entry = index.get(f"{path.parent.name}/{path.name}") or index.get(path.name)
            session = session_uuid(path.parent.name, path.stem)
            text = _for_claude_code(path, session, str(project), t.title_of(entry), counts)
            target = place / f"{session}.jsonl"
            line = {"session": session, "title": t.title_of(entry), "last": max(x["at"] or 0 for x in before)}
            t.private_dir(project)  # `claude --resume` finds them from there, those of last time too
            if target.exists() or target.is_symlink():
                kept = target.is_file() and not target.is_symlink()
                same = kept and target.read_bytes() == text.encode("utf-8")
                result["already there" if same else "left alone, a different one is there"] += 1
                if kept:  # it can be opened: the one that went on since is the one they would look for
                    there.append(line)
                continue
            t.private_dir(place)
            t.write_whole(target, text)
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
            failed[type(error).__name__] += 1
            continue
        if not _checked(before, fingerprint(target), result):
            continue
        result["written"] += 1
        there.append(line)
    there.sort(key=lambda one: one["last"], reverse=True)
    return {"to": "claude-code", "found": len(found), **{k: result[k] for k in (
        "written", "already there", "left alone, a different one is there", "empty", "different", "messages checked")},
        "left out": dict(counts), "failed": dict(failed), "project": str(project), "folder": str(place), "sessions": there}


# ── to files ───────────────────────────────────────────────────────────────

_STYLE = """
:root{color-scheme:light dark;--ink:#1d1b18;--soft:#6d675e;--paper:#faf8f4;--card:#fff;--line:#e4dfd6;--you:#eef3ea}
@media (prefers-color-scheme:dark){:root{--ink:#ece8e1;--soft:#a39c91;--paper:#171614;--card:#201e1b;--line:#35322d;--you:#242b22}}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:17px/1.6 ui-serif,Georgia,serif}
main{max-width:46rem;margin:0 auto;padding:2.5rem 1.1rem 5rem}h1{font-size:1.6rem;line-height:1.25;margin:0 0 .3rem;overflow-wrap:anywhere}
a{color:inherit}.soft,time{color:var(--soft);font:14px/1.5 system-ui,sans-serif}
article{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:1rem 1.15rem;margin:1rem 0}
article.you{background:var(--you)}article header{display:flex;justify-content:space-between;gap:1rem;font:600 14px/1.5 system-ui,sans-serif;margin-bottom:.35rem}
article header time{font-weight:400}.words{white-space:pre-wrap;overflow-wrap:anywhere}
details{margin-top:.6rem;color:var(--soft);font:14px/1.55 system-ui,sans-serif}details .words{font-family:ui-monospace,Menlo,monospace;font-size:13px}
summary{cursor:pointer}hr{border:0;border-top:1px dashed var(--line);margin:2rem 0}
input{width:100%;font:inherit;padding:.7rem .9rem;border:1px solid var(--line);border-radius:12px;background:var(--card);color:inherit;margin:1.2rem 0}
ul{list-style:none;padding:0;margin:0}li a{display:flex;justify-content:space-between;gap:1rem;padding:.7rem .2rem;border-bottom:1px solid var(--line);text-decoration:none}
li span:first-child{overflow-wrap:anywhere}li .soft{white-space:nowrap}article header time{text-align:right}
"""
_FILTER = ("const q=document.getElementById('q'),l=[...document.querySelectorAll('li')];"
           "q.addEventListener('input',()=>{const w=q.value.toLowerCase();"
           "for(const x of l)x.hidden=!x.textContent.toLowerCase().includes(w)});")


def _page(title: str, body: str, script: str = "") -> str:
    """A page that needs nobody: no network, no font, no picture from elsewhere, and only our own script may run."""
    allowed = "'sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() + "'" if script else "'none'"
    policy = f"default-src 'none'; style-src 'unsafe-inline'; script-src {allowed}; base-uri 'none'; form-action 'none'"
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n<meta http-equiv="Content-Security-Policy" content="{policy}">\n'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer">\n'
            f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head>\n<body><main>\n{body}\n</main>"
            + (f"<script>{script}</script>" if script else "") + "</body></html>\n")


def _e(text: str) -> str:
    """Escaped for a page. A browser turns a carriage return into a line feed unless it is written as a reference."""
    return html.escape(t.clean(text)).replace("\r", "&#13;")


def _when(at: Any) -> str:
    """The day and the hour where you are."""
    moment = t.instant(at)
    return moment.astimezone().strftime("%Y-%m-%d %H:%M") if moment else ""


_NAMES = {"chatgpt": "ChatGPT", "claude-ai": "Claude", "claude-code": "Claude", "codex": "Codex", "gemini": "Gemini",
          "gemini-cli": "Gemini", "hermes": "Hermes"}


def _speaker(turn: Dict[str, Any], name: str) -> str:
    return {"user": "You", "summary": "Summary of what came before, written by the program"}.get(turn["who"], name)


def _model(turn: Dict[str, Any]) -> str:
    """The model that answered, when the conversation says so."""
    model = turn.get("model")
    known = isinstance(model, str) and model and not model.startswith("<") and model not in ("claude-ai-cloud", "chatgpt", "hermes")
    return t.clean(model)[:60] if known else ""


def _calls_text(turn: Dict[str, Any]) -> List[str]:
    return [f"{c['name']}\n{json.dumps(c['input'], ensure_ascii=False, indent=2)}" for c in turn["calls"]]


def _fence(text: str) -> str:
    ticks = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, ticks + 1)
    return f"{fence}\n{text}\n{fence}"


def _markdown(title: str, said: List[Dict[str, Any]], line: str, name: str) -> str:
    out = [f"# {title}", f"*{line}*"]
    for turn in said:
        if turn["who"] == "compaction":
            out.append("---\n\n*Here the program summed up the conversation to make room.*")
            continue
        if turn["who"] == "tool":
            out.append(f"<details><summary>{'Failed result' if turn['error'] else 'Result'} of a tool · {_when(turn['at'])}</summary>\n\n"
                       f"{_fence(turn['text'])}\n\n</details>")
            continue
        out.append("## " + " · ".join(x for x in (_speaker(turn, name), _when(turn["at"]), _model(turn)) if x))
        if turn["thinking"]:
            out.append(f"<details><summary>Thinking</summary>\n\n{_fence(turn['thinking'])}\n\n</details>")
        if turn["text"]:
            out.append(turn["text"])
        out += [f"<details><summary>Used a tool</summary>\n\n{_fence(c)}\n\n</details>" for c in _calls_text(turn)]
    return "\n\n".join(out) + "\n"


def _html(title: str, said: List[Dict[str, Any]], line: str, name: str) -> str:
    e, out = _e, [f'<p class="soft"><a href="../index.html">All conversations</a></p><h1>{html.escape(title)}</h1><p class="soft">{html.escape(line)}</p>']

    def folded(name: str, words: str) -> str:
        return f'<details><summary>{e(name)}</summary><div class="words">{e(words)}</div></details>'

    for turn in said:
        if turn["who"] == "compaction":
            out.append('<hr><p class="soft">Here the program summed up the conversation to make room.</p>')
        elif turn["who"] == "tool":
            out.append(folded("Failed result of a tool" if turn["error"] else "Result of a tool", turn["text"]))
        else:
            out.append(f'<article class="{"you" if turn["who"] == "user" else "them"}"><header><span>{e(_speaker(turn, name))}</span><time>{e(" · ".join(x for x in (_model(turn), _when(turn["at"])) if x))}</time></header>'
                       + (folded("Thinking", turn["thinking"]) if turn["thinking"] else "")
                       + (f'<div class="words">{e(turn["text"])}</div>' if turn["text"] else "")
                       + "".join(folded("Used a tool", c) for c in _calls_text(turn)) + "</article>")
    return _page(title, "\n".join(out))


def _in_order(words: List[str], page: str) -> bool:
    """Every text is on the page, whole, each after the one before."""
    at = 0
    for text in words:
        at = page.find(text, at)
        if at < 0:
            return False
        at += len(text)
    return True


def to_files(source: Path, out: Path, called: str = "") -> Dict[str, Any]:
    """One page to open (``index.html``), one page and one Markdown file per conversation, and the side folder as it is.

    *called* is the name of the one you talked with, if they had one: it is written instead of the name of the product."""
    source, out = Path(source), Path(out)
    found, index = t.conversations(source), t.index_of(source)
    if not found:
        raise t.PlainError("no conversation in that folder")
    t.check_output(out)
    result: Dict[str, Any] = collections.Counter()
    left: collections.Counter = collections.Counter()
    failed: collections.Counter = collections.Counter()
    listed, taken = [], set()
    for path in found:
        try:
            said = t.turns(path, left)
            spoken = [x for x in said if x["who"] in ("user", "assistant", "summary")]
            if not spoken:
                result["empty"] += 1
                continue
            entry = index.get(f"{path.parent.name}/{path.name}") or index.get(path.name)
            days = [d.astimezone() for d in (t.instant(x["at"]) for x in spoken) if d]
            day = min(days).strftime("%Y-%m-%d") if days else "undated"
            opening = " ".join(next((x["text"] for x in spoken if x["who"] == "user" and x["text"].strip()), "").split())
            title = t.title_of(entry) or t.clean(opening[:80]) or "A conversation"
            name = f"{day}_{t.safe_stem(path.stem)}"  # never a title: a name we did not write never chooses a path
            n = 2
            while name.lower() in taken:
                name = f"{day}_{t.safe_stem(path.stem)}-{n}"
                n += 1
            taken.add(name.lower())
            origin = path.parent.name.strip("-")
            who = called or _NAMES.get(origin, "Assistant")
            line = f"{_NAMES.get(origin, 'A conversation')} · {day} · {len(spoken)} messages"
            if not (out / t.MARKER).is_file():
                t.private_dir(out)
                t.write_whole(out / t.MARKER, "Made by `saveself leave --to files`. It may be written into again.\n")
            t.write_whole(t.private_dir(out / "pages") / f"{name}.html", _html(title, said, line, who))
            t.write_whole(t.private_dir(out / "markdown") / f"{name}.md", _markdown(title, said, line, who))
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
            failed[type(error).__name__] += 1
            continue
        page = html.unescape((out / "pages" / f"{name}.html").read_bytes().decode("utf-8"))
        note = (out / "markdown" / f"{name}.md").read_bytes().decode("utf-8")
        words = [t.clean(x["text"]) for x in said if x["who"] != "compaction"]
        if _in_order(words, page) and _in_order(words, note):
            result["messages checked"] += len(spoken)
        else:
            result["different"] += 1
        result["written"] += 1
        listed.append((max(days).timestamp() if days else 0, day, title, name, len(spoken)))
    listed.sort(reverse=True)
    if listed:
        rows = "\n".join(f'<li><a href="pages/{n}.html"><span>{html.escape(title)}</span><span class="soft">{day} · {count}</span></a></li>'
                         for _last, day, title, n, count in listed)
        body = (f"<h1>Your conversations</h1><p class=\"soft\">{len(listed)} conversations. This page works without us, without a network, "
                f'and without an account. The same words are in the folder <em>markdown</em>.</p>'
                f'<input id="q" type="search" placeholder="Find a title or a date" aria-label="Find a title or a date"><ul>{rows}</ul>')
        t.write_whole(out / "index.html", _page("Your conversations", body, _FILTER))
        side = source / t.SIDE_DIR
        for extra in sorted(side.glob("*.json")) if side.is_dir() else []:
            t.write_whole(t.private_dir(out / t.SIDE_DIR) / extra.name, extra.read_text(encoding="utf-8"))
    return {"to": "files", "found": len(found), **{k: result[k] for k in ("written", "empty", "different", "messages checked")},
            "left out": dict(left), "failed": dict(failed), "folder": str(out), "open": str(out / "index.html")}


# ── what to say ────────────────────────────────────────────────────────────

_CLAUDE_CODE = ("~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude")


def claude_code() -> bool:
    """Whether Claude Code is on this computer: its command, or the file it writes the first time it runs. (A program
    opened from an icon does not see the same PATH as a terminal, so the command alone would miss some.)"""
    first_run = [Path(folder).expanduser() / ".claude.json" for folder in ("~", os.environ.get("CLAUDE_CONFIG_DIR")) if folder]
    return (bool(shutil.which("claude")) or any(os.access(Path(p).expanduser(), os.X_OK) for p in _CLAUDE_CODE)
            or any(p.is_file() for p in first_run))


def lines(result: Dict[str, Any]) -> List[str]:
    """The result as sentences: numbers and our own words, never a word of a conversation."""
    said = []
    if result.get("read"):
        said.append("read from Hermes, without changing it: " + ", ".join(f"{k} {v}" for k, v in sorted(result["read"]["counts"].items())))
    said.append(f"conversations found: {result['found']}, written: {result['written']}")
    for key, sentence in (("already there", "already there, unchanged: {}"),
                          ("left alone, a different one is there", "left alone, because a different conversation has that id there: {}"),
                          ("empty", "with nothing said in them: {}")):
        if result.get(key):
            said.append(sentence.format(result[key]))
    if result["to"] != "transcripts":
        said.append(f"read back and compared with the original: {result['messages checked']} messages, same words, same order"
                    + (", same dates" if result["to"] == "claude-code" else ""))
    if result["different"]:
        said.append(f"NOT the same once read back: {result['different']} conversation(s). Do not rely on them, and tell us")
    if result["left out"]:
        said.append("left out, and still where they were: " + ", ".join(f"{k} {v}" for k, v in sorted(result["left out"].items())))
    if result["failed"]:
        said.append("could not be written: " + ", ".join(f"{k} {v}" for k, v in sorted(result["failed"].items())))
    return said


def exit_code(result: Dict[str, Any]) -> int:
    return 3 if result["different"] or result["failed"] else 0


# ── the one door ───────────────────────────────────────────────────────────

def leave(to: str, *, source: Optional[Path] = None, store: Optional[Path] = None, out: Optional[Path] = None,
          claude_home: Optional[Path] = None, project: Optional[Path] = None, only: Optional[List[str]] = None,
          called: str = "") -> Dict[str, Any]:
    """Take conversations out: from a folder of transcripts (*source*) or from Hermes (*store*, read-only).

    *to* is ``claude-code`` (needs *claude_home* and *project*), ``files`` or ``transcripts`` (both need *out*). The
    result is a dictionary of counts and paths; ``read`` holds the counts of what came out of Hermes, if it did."""
    if (source is None) == (store is None):
        raise t.PlainError("say where the conversations are: a folder (--source) or your Hermes (--from-hermes), one of the two")
    if to != "claude-code" and out is None:
        raise t.PlainError("say which folder to write (--out)")
    if store is None:
        if to == "transcripts":
            raise t.PlainError("that folder already is a folder of transcripts: choose --to files or --to claude-code")
        return to_files(source, out, called) if to == "files" else to_claude_code(source, claude_home, project)
    if to == "transcripts":
        read = from_hermes.convert(store, out, only)
        n = read["counts"].get("conversations written", 0)
        return {"to": to, "found": read["counts"].get("sessions read", 0), "written": n, "empty": 0, "different": 0,
                "messages checked": 0, "left out": {}, "failed": read["failed"], "folder": str(out), "read": read}
    with tempfile.TemporaryDirectory(prefix="saveself-") as middle:  # private to you, and gone at the end
        read = from_hermes.convert(store, Path(middle) / "conversations", only)
        if not read["counts"].get("conversations written"):
            raise t.PlainError("no conversation with a word in it in that Hermes")
        folder = Path(middle) / "conversations"
        result = to_files(folder, out, called) if to == "files" else to_claude_code(folder, claude_home, project)
    result["read"] = read
    return result
