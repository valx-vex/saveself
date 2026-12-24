"""The proof of a round trip: two copies of a conversation, compared without showing a word of either.

A conversation is a list of turns, and each turn becomes who spoke, the SHA-256 of what was said, and the instant, to
the millisecond. Results of tools are matched to their call, because the import puts each one right after it.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Union

from . import transcripts as t


def _hash(text: str) -> str:
    return hashlib.sha256(t.clean(text).encode("utf-8")).hexdigest()


def fingerprint(path: Path) -> List[Dict[str, Any]]:
    """One line per turn: ``who``, ``words`` (a hash), ``at`` (epoch milliseconds, or None), ``call`` for a result."""
    made = []
    for turn in t.turns(path):
        if turn["who"] == "compaction":
            continue
        moment = t.instant(turn["at"])
        said = [turn["text"], turn["thinking"]] + [[c["name"], c["input"]] for c in turn["calls"]]
        if turn["who"] == "tool":
            said.append(turn["error"])
        made.append({"who": turn["who"], "words": _hash(json.dumps(said, sort_keys=True, ensure_ascii=False)),
                     "at": round(moment.timestamp() * 1000) if moment else None,
                     "call": turn.get("call_id") if turn["who"] == "tool" else None})
    return made


def compare(before: Union[Path, List[Dict[str, Any]]], after: Union[Path, List[Dict[str, Any]]]) -> List[str]:
    """What differs, as sentences with ranks and kinds only. An empty list is the proof."""
    before = before if isinstance(before, list) else fingerprint(before)
    after = after if isinstance(after, list) else fingerprint(after)
    found = []
    for name, keep in (("what was said", lambda x: x["who"] != "tool"), ("tool results", lambda x: x["who"] == "tool")):
        a, b = [x for x in before if keep(x)], [x for x in after if keep(x)]
        if name == "tool results":  # each follows its call: their order among the turns is the call's
            order = lambda x: (str(x["call"]), x["words"])
            a, b = sorted(a, key=order), sorted(b, key=order)
        if len(a) != len(b):
            found.append(f"{name}: {len(a)} before, {len(b)} after")
        for rank, (x, y) in enumerate(zip(a, b), start=1):
            for key, sentence in (("who", "not the same speaker"), ("words", "not the same words"), ("at", "not the same date")):
                if x[key] != y[key]:
                    found.append(f"{name}, number {rank}: {sentence}")
                    break
            if len(found) > 20:
                return found + ["and more"]
    return found
