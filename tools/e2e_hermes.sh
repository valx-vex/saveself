#!/bin/bash
# End-to-end proof in a throwaway HOME: install this plugin into a real Hermes,
# build a synthetic world, dry-run, import, reopen with a fresh process, re-import.
# Usage: tools/e2e_hermes.sh <hermes command> <python of that Hermes> [plugin source, default: this repo]
# Nothing outside the throwaway HOME is read or written.
set -u
HERMES_BIN="$1"; HERMES_PY="$2"; SRC="${3:-file://$(cd "$(dirname "$0")/.." && pwd)}"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORLD="$(mktemp -d "${TMPDIR:-/tmp}/saveself-e2e.XXXXXX")"
export HOME="$WORLD/home" HERMES_HOME="$WORLD/home/.hermes" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$HERMES_HOME"; cd "$WORLD"
step() { printf '\n== %s\n' "$*"; }
# The world holds 5 conversations, 1 subagent transcript and 1 workflow journal. By default
# only the conversations become sessions: 5. With --include-subagents, the subagent too: 6.
# A journal never does.
EXPECTED=${SAVESELF_E2E_SESSIONS:-5}
resumable() { "$HERMES_PY" "$HERE/e2e_check_world.py" "$HERMES_HOME" 2>&1 | grep -c '^resume '; }
fail() { printf 'E2E FAILED: %s (world kept at %s)\n' "$*" "$WORLD"; exit 1; }
step "install and enable"; "$HERMES_BIN" plugins install "$SRC" >/dev/null 2>&1 \
  || { echo "this Hermes asks the person before it installs: answering yes"; "$HERMES_BIN" plugins install --force "$SRC" >/dev/null 2>&1; } \
  || fail "install"
"$HERMES_BIN" plugins enable saveself >/dev/null 2>&1 || fail "enable"
step "world"; "$HERMES_PY" "$HERE/e2e_make_world.py" "$HERMES_HOME" "$WORLD/cc/projects" || fail "world"
step "doctor"; "$HERMES_BIN" saveself doctor --source "$WORLD/cc/projects" || fail "doctor"
step "dry run"; before=$(shasum -a 256 "$HERMES_HOME/state.db" | cut -d' ' -f1)
out=$("$HERMES_BIN" saveself import --source "$WORLD/cc/projects" --dry-run 2>&1) || { printf '%s\n' "$out"; fail "dry run"; }
printf '%s\n' "$out"
printf '%s' "$out" | grep -q "compaction boundaries: 2 counted, 0 not counted" || fail "the two compactions (Claude Code's flag, the mod's header) were not both counted"
[ "$(shasum -a 256 "$HERMES_HOME/state.db" | cut -d' ' -f1)" = "$before" ] || fail "dry run changed the live store"
step "import"; "$HERMES_BIN" saveself import --source "$WORLD/cc/projects" || fail "import"
step "fresh process"; out=$("$HERMES_PY" "$HERE/e2e_check_world.py" "$HERMES_HOME" 2>&1) || fail "check"
printf '%s\n' "$out"
printf '%s' "$out" | grep -q "journal_mode was delete" && fail "Hermes had to switch the journal mode back"
[ "$(printf '%s' "$out" | grep -c '^resume ')" = "$EXPECTED" ] || fail "expected $EXPECTED imported sessions"
printf '%s' "$out" | grep -E '^rows ' | grep -v 'active_system 0$' && fail "a system row is active in an imported session"
printf '%s' "$out" | grep -q "integrity: ok" || fail "integrity"
printf '%s' "$out" | grep -E "^first session_20261005_" | grep -q "'\[Compaction" || fail "the session compacted under the mod does not replay from its summary"
step "re-import"; after=$(shasum -a 256 "$HERMES_HOME/state.db" | cut -d' ' -f1)
"$HERMES_BIN" saveself import --source "$WORLD/cc/projects" | tail -2
[ "$(shasum -a 256 "$HERMES_HOME/state.db" | cut -d' ' -f1)" = "$after" ] || fail "re-import changed the live store"
step "a conversation that went on after its import"
printf '%s\n' '{"type": "user", "uuid": "late1", "parentUuid": null, "timestamp": "2026-10-05T10:00:00.000Z", "sessionId": "11111111-2222-3333-4444-555555555555", "isSidechain": false, "cwd": "/tmp/synthetic", "message": {"role": "user", "content": "SYNTH one more, later"}}' \
  >> "$WORLD/cc/projects/-tmp-synthetic-demo/11111111-2222-3333-4444-555555555555.jsonl"
out=$("$HERMES_BIN" saveself import --source "$WORLD/cc/projects" 2>&1) || fail "import after a transcript grew"
printf '%s\n' "$out" | grep -E 'changed since|grew after|nothing new'
printf '%s' "$out" | grep -q "1 of them changed since their import" || fail "the grown transcript was not named"
[ "$(shasum -a 256 "$HERMES_HOME/state.db" | cut -d' ' -f1)" = "$after" ] || fail "a grown transcript changed the live store"
step "include subagents"
out=$("$HERMES_BIN" saveself import --source "$WORLD/cc/projects" --include-subagents 2>&1) || fail "import --include-subagents"
printf '%s\n' "$out" | grep -E 'imported into the copy|brought in'
printf '%s' "$out" | grep -q "no conversation in it: 1" || fail "the workflow journal was not left out as a non-conversation"
[ "$(resumable)" = "$((EXPECTED + 1))" ] || fail "expected the subagent as one more session"
step "poison: a transcript with a lone surrogate (half an emoji)"
"$HERMES_PY" - "$WORLD/cc/projects/-tmp-synthetic-demo" <<'PYEOF'
import json, sys
from pathlib import Path
sid = "deadbeef-0000-1111-2222-333333333333"
recs = [{"type": "user", "uuid": "p1", "parentUuid": None, "timestamp": "2026-10-04T10:00:00.000Z", "sessionId": sid,
         "isSidechain": False, "cwd": "/tmp/synthetic", "message": {"role": "user", "content": "SYNTH half an emoji: \ud83d end"}},
        {"type": "assistant", "uuid": "p2", "parentUuid": None, "timestamp": "2026-10-04T10:00:05.000Z", "sessionId": sid,
         "isSidechain": False, "cwd": "/tmp/synthetic", "message": {"role": "assistant", "id": "msg_p", "model": "synthetic",
         "content": [{"type": "text", "text": "SYNTH answer"}]}}]
Path(sys.argv[1], f"{sid}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
PYEOF
before=$(shasum -a 256 "$HERMES_HOME/state.db" | cut -d' ' -f1)
"$HERMES_BIN" saveself import --source "$WORLD/cc/projects"; code=$?
now=$(shasum -a 256 "$HERMES_HOME/state.db" | cut -d' ' -f1)
if [ "$code" = 0 ]; then
  out=$("$HERMES_PY" "$HERE/e2e_check_world.py" "$HERMES_HOME" 2>&1) || fail "check after poison"
  printf '%s' "$out" | grep -q "integrity: ok" || fail "integrity after poison"
  [ "$(printf '%s' "$out" | grep -c '^resume ')" = "$((EXPECTED + 2))" ] || fail "the poisoned transcript was not imported resumable"
  echo "poison: the engine imported it, and it resumes"
else
  [ "$now" = "$before" ] || fail "a refused import changed the live store"
  echo "poison: the engine refused it (code $code), and the live store is untouched"
fi

step "a transcript that cannot be read"
sid=c1c1c1c1-0000-0000-0000-000000000001
printf '%s\n' '{"type": "user", "uuid": "u1", "parentUuid": null, "timestamp": "2026-10-06T10:00:00.000Z", "sessionId": "'$sid'", "isSidechain": false, "cwd": "/tmp/synthetic", "message": 42}' \
  > "$WORLD/cc/projects/-tmp-synthetic-demo/$sid.jsonl"
before=$(shasum -a 256 "$HERMES_HOME/state.db" | cut -d' ' -f1)
out=$("$HERMES_BIN" saveself import --source "$WORLD/cc/projects" 2>&1); code=$?
printf '%s\n' "$out" | grep -E 'STOP|'$sid'|point --source'
[ "$code" = 3 ] || fail "an unreadable transcript should stop the import with code 3 (got $code)"
printf '%s' "$out" | grep -q "$sid.jsonl (" || fail "the unreadable transcript was not named"
[ "$(shasum -a 256 "$HERMES_HOME/state.db" | cut -d' ' -f1)" = "$before" ] || fail "a refused import changed the live store"

printf '\nE2E PASSED (world kept at %s)\n' "$WORLD"
