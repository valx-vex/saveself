# Changelog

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
