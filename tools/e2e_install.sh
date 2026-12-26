#!/bin/bash
# The installer, end to end, in throwaway home folders. Needs the internet (uv and Python are really downloaded).
#   bash tools/e2e_install.sh <an empty folder to work in>
set -u
W="${1:?an empty folder to work in}"; [ -d "$W" ] && [ -z "$(ls -A "$W")" ] || { echo "$W must exist and be empty"; exit 2; }
R="$(cd "$(dirname "$0")/.." && pwd)"; I="$R/install.sh"; bad=0
ok() { if [ "$1" = 0 ]; then echo "PASS  $2"; else echo "FAIL  $2"; bad=1; fi; }
tar -czf "$W/a.tar.gz" -C "$(dirname "$R")" --exclude .git "$(basename "$R")"
run() { h="$1"; shift; (cd "${CWD:-/}" && env -i HOME="$h" SHELL="${SH:-/bin/zsh}" PATH="${P:-/usr/bin:/bin:/usr/sbin:/sbin}" SAVESELF_ARCHIVE="${A:-$W/a.tar.gz}" /bin/bash -s -- "$@" < "${S:-$I}" > "$h.log" 2>&1); }
h="$W/one"; mkdir "$h"; printf 'export A=1' > "$h/.zprofile"; cp "$h/.zprofile" "$W/profile.before"
run "$h"; ok $? "installs"
env -i HOME="$h" PATH=/usr/bin:/bin "$h/.local/bin/saveself" --version | grep -q '^saveself '; ok $? "the command answers"
env -i HOME="$h" PATH=/usr/bin:/bin /bin/zsh -lc 'command -v saveself' | grep -q "$h/.local/bin/saveself"; ok $? "a new Terminal finds it"
PYTHONPATH="$h/.saveself/libs" "$(ls -d "$h"/.saveself/python/cpython-*/bin/python3 | head -1)" -c 'import psutil; psutil.Process().name()'; ok $? "psutil is there, and works"
mkdir "$W/trap"; for m in json argparse saveself_core sqlite3; do echo "open('$W/TRAPPED','w')" > "$W/trap/$m.py"; done
(cd "$W/trap" && env -i HOME="$h" PATH=/usr/bin:/bin "$h/.local/bin/saveself" --version >/dev/null 2>&1); [ ! -e "$W/TRAPPED" ]; ok $? "files in the current folder are never run"
run "$h"; ok $? "installs again on top"
[ "$(grep -c 'added by SAVESELF' "$h/.zprofile")" = 1 ]; ok $? "one line in the profile, not two"
echo mine > "$h/.saveself/my-notes.txt"; mkdir -p "$h/Applications/Other.app"
mkdir -p "$h/SAVESELF" "$h/saved-conversations" "$h/.hermes"; echo words > "$h/SAVESELF/ours.txt"; echo whole > "$h/.hermes/state.db.saveself-backup-1"
run "$h" --uninstall; ok $? "uninstalls"
grep -qF "$h/SAVESELF" "$h.log" && grep -qF "$h/saved-conversations" "$h.log" && grep -qF "$h/.hermes/state.db.saveself-" "$h.log"; ok $? "says where the conversations are, all three places"
grep -q "no page there that you can open" "$h.log" && grep -q "Plain files" "$h.log"; ok $? "without pages, says so, and how to get them"
[ "$(cat "$h/SAVESELF/ours.txt")" = words ] && [ "$(cat "$h/.hermes/state.db.saveself-backup-1")" = whole ]; ok $? "and they are still there"
last() { [ "$(tail -1 "$h.log")" = "Exit at every door. We won't ask why." ]; }
last; ok $? "the last thing they read is the promise"
[ "$(cat "$h/.saveself/my-notes.txt")" = mine ] && [ -d "$h/Applications/Other.app" ]; ok $? "what it did not make is still there"
[ ! -e "$h/.local/bin/saveself" ] && [ ! -e "$h/Applications/SAVESELF.app" ] && [ ! -e "$h/.saveself/python" ]; ok $? "what it made is gone"
[ "$(cat "$h/.zprofile")" = "$(cat "$W/profile.before")" ]; ok $? "the profile reads as before"
mkdir -p "$h/SAVESELF/files/chatgpt" "$h/SAVESELF/files/claude ai"; echo page > "$h/SAVESELF/files/chatgpt/index.html"; echo page > "$h/SAVESELF/files/claude ai/index.html"
run "$h" --uninstall; ok $? "uninstalls twice without a fuss"
grep -qF "$h/SAVESELF/files/chatgpt/index.html" "$h.log" && grep -qF "$h/SAVESELF/files/claude ai/index.html" "$h.log" && ! grep -q "no page there" "$h.log"; ok $? "with pages, names the ones to open"
last; ok $? "and it is still the last thing the second time"
h="$W/bare"; mkdir "$h"; run "$h" && [ -s "$h/.zprofile" ] && run "$h" --uninstall && [ ! -e "$h/.zprofile" ] && [ ! -e "$h/.saveself" ]; ok $? "a home with no profile gets none left behind"
! grep -qE "/SAVESELF$|saved-conversations|state.db" "$h.log"; ok $? "names no place that does not exist"
h="$W/looked"; mkdir "$h"; run "$h" && mkdir "$h/SAVESELF" && echo {} > "$h/SAVESELF/.open.json" && run "$h" --uninstall && ! grep -qE "Not a word|conversations are here" "$h.log"; ok $? "a page only opened: no words are spoken of, there are none"
h="$W/linked"; mkdir -p "$h/.saveself" "$W/elsewhere"; echo keep > "$W/elsewhere/keep"; ln -s "$W/elsewhere" "$h/.saveself/app.previous"; run "$h" && run "$h" --uninstall; [ "$(cat "$W/elsewhere/keep")" = keep ]; ok $? "a link out of its folder is never followed to delete"
h="$W/hermes"; mkdir -p "$h/.local/bin"; printf '#!/bin/sh\n' > "$h/.local/bin/hermes"; chmod 755 "$h/.local/bin/hermes"; run "$h" && ! grep -q "isn't on this computer" "$h.log"; ok $? "a Hermes just installed is seen, even in the same Terminal"
h="$W/taken"; mkdir -p "$h/.local/bin"; echo theirs > "$h/.local/bin/saveself"; run "$h"; [ $? = 1 ] && [ "$(cat "$h/.local/bin/saveself")" = theirs ] && [ ! -e "$h/.zprofile" ]; ok $? "somebody else's saveself is left alone"
h="$W/cut"; mkdir "$h"; n=$(wc -c < "$I"); for q in 20 50 80 99; do head -c $((n * q / 100)) "$I" > "$W/cut.sh"; S="$W/cut.sh" run "$h"; done; [ -z "$(ls -A "$h")" ]; ok $? "a download cut short does nothing at all"
h="$W/swapped"; mkdir "$h"; sed 's/UV_SUM=[0-9a-f]\{8\}/UV_SUM=00000000/' "$I" > "$W/swapped.sh"; S="$W/swapped.sh" run "$h"; [ $? = 1 ] && [ ! -e "$h/.saveself/uv/uv" ] && grep -q 'not the one I expected' "$h.log"; ok $? "a swapped uv is refused, unopened"
h="$W/nothing"; mkdir "$h"; echo no > "$W/bad.tar.gz"; A="$W/bad.tar.gz" run "$h"; [ $? = 1 ] && [ ! -e "$h/.local" ]; ok $? "a broken archive stops before the command is placed"
h="$W/a space"; mkdir "$h"; run "$h" && env -i HOME="$h" PATH=/usr/bin:/bin "$h/.local/bin/saveself" --version >/dev/null; ok $? "a home folder with a space in its name"
exit $bad
