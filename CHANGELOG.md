# Changelog

## 0.1.1

- A compaction summary rebuilt by a compaction mod (no Claude Code flag, a `[Compaction à découvert …]` header line) is recognized. Records the harness wrote between a boundary and its summary (hook output, a subagent's record, a lone tool reply) no longer hide it.
- The import says how many compactions it counted, and names those whose summary it could not recognize.
- Messages are stored and replayed in the order of the transcript file, not sorted by date: the replay of a compacted session starts with its summary again.
- A line of a transcript that is not a JSON object is skipped and counted, instead of failing the whole file. An unreadable `--source` is refused. `--limit` counts only the transcripts it imports.

## 0.1.0

First release.

- `hermes saveself doctor`, `import` (with `--dry-run`) and `restore`.
- Import into a work copy, a replay check on every imported session, then an atomic swap with a dated backup. Nothing is ever deleted.
- Holder scan through Hermes's own maintenance check; an unfinished scan counts as "held".
- Your conversations by default; subagent transcripts only with `--include-subagents`, each as its own archived session; workflow journals never. `doctor` and `import` say how many of each they found.
- A conversation that grew after its import is named, not imported again.
- A transcript that fails is named with its error type and the way forward; a folder under `--source` that cannot be read is named instead of skipped in silence.
- Disk check sized on a measured import (the store grows by about half the transcripts), counted generously.
- Tested end to end on Hermes Agent v0.23.1 in a throwaway home, with synthetic transcripts.
