"""What every reader shares: an export is read as a stream and trusted with nothing, and the folder of
transcripts it becomes is private, written whole, and safe to convert into again. Standard library only.
"""
import datetime
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path

DEFAULT_CHUNK = 8 * 1024 * 1024
_SAFE_STEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_SAFE_TYPE = re.compile(r"[a-z][a-z0-9_]{0,39}")
_LONE_SURROGATE = re.compile("[\ud800-\udfff]")
MARKER = ".saveself-convert"  # written in a folder this tool made: a later export may be converted into it again
SIDE_DIR = "outside-the-thread"
_FINDER_FILES = (".DS_Store",)
_RESERVED_STEMS = ("conversations", "alternate-takes", "chatgpt-alternate-takes")  # names of our own index files


class PlainError(Exception):
    """An error whose message is ours, a full sentence that is safe to print: it never holds a word of an export."""


class NotAnExport(PlainError):
    pass


class OutputProblem(PlainError):
    pass


def describe(error):
    """What to tell a person about an error: our own sentence, or only the NAME of the error. The text of an
    exception raised while reading an export may hold a piece of a chat, so it is never printed."""
    if isinstance(error, PlainError):
        return str(error)
    detail = f" ({error.strerror})" if isinstance(error, OSError) and error.strerror else ""
    return f"cannot read this export: {type(error).__name__}{detail}"


def _clean(text):
    """Half an emoji (a lone surrogate) cannot be written as UTF-8: it becomes U+FFFD, as the engine does."""
    return _LONE_SURROGATE.sub("\ufffd", text)


def _dicts(value):
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _s(value):
    """A string, or "" ."""
    return value if isinstance(value, str) else ""


def _t(value):
    """Text for a title or a name: a string, or a number written out, or ""."""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return ""


def _printable_type(name):
    """A block type name that is safe to print; anything else is called "other" (an export can put anything there)."""
    return name if isinstance(name, str) and _SAFE_TYPE.fullmatch(name) else "other"


def _file_stem(conversation_id, conv=None):
    """A file name made from a conversation id. An id that is not a plain token (a path, a dot, a separator, nothing
    at all) never becomes part of a path: a short stable hash stands in for it."""
    cid = conversation_id if isinstance(conversation_id, str) else ""
    if _SAFE_STEM.fullmatch(cid) and cid.lower() not in _RESERVED_STEMS:
        return cid
    basis = cid or json.dumps(conv, sort_keys=True, ensure_ascii=True, default=str)
    return "conv-" + hashlib.sha1(basis.encode("utf-8", "replace")).hexdigest()[:16]


def _stream_json_array(f, chunk):
    """The elements of a top-level JSON array, one at a time, from a text stream."""
    decoder = json.JSONDecoder()
    buf = f.read(chunk)
    i = 0
    while i < len(buf) and buf[i] in " \n\r\t\ufeff":
        i += 1
    if i >= len(buf) or buf[i] != "[":
        raise NotAnExport("cannot read this export: not a JSON array, this does not look like a conversations.json")
    i += 1
    while True:
        while True:
            while i < len(buf) and buf[i] in " \n\r\t,":
                i += 1
            if i < len(buf):
                break
            more = f.read(chunk)
            if not more:
                raise NotAnExport("cannot read this export: the conversations file is cut short")
            buf, i = more, 0
        if buf[i] == "]":
            return
        while True:
            try:
                obj, end = decoder.raw_decode(buf, i)
                break
            except json.JSONDecodeError:
                # read as much again as is already waiting: a very large object is parsed a few times, not once per chunk
                more = f.read(max(chunk, len(buf) - i))
                if not more:
                    raise
                buf, i = buf[i:] + more, 0
        yield obj
        i = end


def _open_streams(source):
    """Yield a text stream for every ``conversations*.json`` found at ``source`` (a zip, a folder or a json file)."""
    source = Path(source)
    if source.is_dir():
        direct = sorted(p for p in source.glob("conversations*.json") if p.is_file())
        zips = sorted(p for p in source.glob("conversations*.zip") if p.is_file())
        if not direct and not zips:
            raise NotAnExport("cannot read this export: no conversations.json or conversations*.zip in that folder")
        for p in direct + zips:
            yield from _open_streams(p)
    elif source.suffix.lower() == ".zip":
        with zipfile.ZipFile(source) as z:
            names = [n for n in z.namelist() if os.path.basename(n).startswith("conversations") and n.endswith(".json")]
            if not names:
                raise NotAnExport("cannot read this export: no conversations.json inside that zip")
            for name in sorted(names):
                with z.open(name) as raw:
                    yield io.TextIOWrapper(raw, encoding="utf-8")
    else:
        with open(source, "r", encoding="utf-8") as f:
            yield f


def _instant(text):
    """An ISO instant of the export as a UTC datetime, or None."""
    if not text or not isinstance(text, str):
        return None
    try:
        d = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone.utc)
        return d.astimezone(datetime.timezone.utc)
    except (ValueError, OverflowError):
        return None


def _iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def _line(record):
    # Unicode line separators stay escaped: a reader that cuts at them (str.splitlines) would cut a message in two.
    raw = _clean(json.dumps(record, ensure_ascii=False))
    return raw.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029").replace("\x85", "\\u0085")


def _private_dir(path):
    path = Path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def _write_whole(path, text):
    """Write a file beside its place, readable by its owner alone, and move it in when it is complete: a run that
    stops leaves no half file, and a link already sitting at ``path`` is replaced, never followed."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".part-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(_clean(text))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _check_output(out):
    if out.exists() and not out.is_dir():
        raise OutputProblem("the output path is a file, not a folder: choose a new name for the output folder")
    if out.exists() and not (out / MARKER).is_file() and any(p.name not in _FINDER_FILES for p in out.iterdir()):
        raise OutputProblem("the output folder is not empty: choose a new one, so that nothing left from an earlier run is "
                            "imported by mistake (a folder that an earlier convert made can be converted into again)")


def _merged_index(path, new_entries, key, still_there):
    """The entries of an index already in the folder whose files are still there, then this run's (which replace
    the earlier ones of the same key): a later run never makes a name or a take disappear from the index."""
    entries = {}
    try:
        earlier = json.loads(Path(path).read_text(encoding="utf-8"))
        for e in earlier if isinstance(earlier, list) else []:
            if isinstance(e, dict) and still_there(e):
                entries[key(e)] = e
    except (OSError, ValueError):
        pass
    for e in new_entries:
        entries[key(e)] = e
    return list(entries.values())


def _tally(d):
    return ", ".join(f"{k} {v}" for k, v in sorted(d.items())) or "none"


def merge_index(out, entries):
    """outside-the-thread/conversations.json lists every conversation of the folder, whatever it came from."""
    def still_there(e):
        source = e.get("source") if e.get("source") in ("claude-ai", "chatgpt", "codex", "gemini-cli", "hermes") else "claude-ai"
        return not e.get("file") or (out / f"-{source}" / Path(str(e["file"])).name).is_file()

    return _merged_index(out / SIDE_DIR / "conversations.json", entries,
                         lambda e: (e.get("source", "claude-ai"), e.get("file") or f"takes-of:{e.get('conversation_uuid')}"),
                         still_there)
