#!/bin/bash
# SAVESELF, installed in one line:
#
#   curl -fsSL https://raw.githubusercontent.com/valx-vex/saveself/main/install.sh | bash
#
# and removed in one line:
#
#   curl -fsSL https://raw.githubusercontent.com/valx-vex/saveself/main/install.sh | bash -s -- --uninstall
#
# What it does, all of it in your own account, never asking for a password:
#   ~/.saveself/            the program, and a Python of its own (yours, if you have one, is not touched)
#   ~/.local/bin/saveself   the command
#   ~/.zprofile (or ~/.profile)   one marked line, only when ~/.local/bin is not on your PATH yet
#   ~/Applications/SAVESELF.app   on a Mac, an icon that opens SAVESELF
# Your conversations are not read, not copied and not sent anywhere by this script.
{
set -euo pipefail
umask 077

VERSION="${SAVESELF_VERSION:-0.2.0}"
ARCHIVE="${SAVESELF_ARCHIVE:-https://github.com/valx-vex/saveself/archive/refs/tags/v${VERSION}.tar.gz}"
UV_VERSION="0.14.0"
PYTHON_VERSION="3.14"
MARK="# added by SAVESELF"

step() { printf '\n==> %s\n' "$1"; }
line() { printf '    %s\n' "$1"; }
stop() { printf '\nSTOPPED: %s\n' "$1" >&2; printf 'Nothing of yours was changed. You can run the same line again.\n' >&2; exit 1; }

[ -n "${HOME:-}" ] && [ -d "$HOME" ] || stop "I can't find your home folder."
ROOT="$HOME/.saveself"
LINK="$HOME/.local/bin/saveself"
APP="$HOME/Applications/SAVESELF.app"
case "$(basename "${SHELL:-/bin/zsh}")" in zsh) PROFILE="$HOME/.zprofile" ;; bash) PROFILE="$HOME/.bash_profile"; [ -f "$PROFILE" ] || PROFILE="$HOME/.profile" ;; *) PROFILE="$HOME/.profile" ;; esac

# The only place where this script deletes a folder: one it made itself, by a name on this list.
forget() {
  case "$1" in
    app|app.new|app.previous|libs|python|uv|bin|cache|download) if [ -e "$ROOT/$1" ] || [ -L "$ROOT/$1" ]; then rm -r "${ROOT:?}/$1"; fi ;;
    icon) if ours_app; then rm -r "${APP:?}"; fi ;;
    *) stop "I was about to delete something that isn't mine ($1)." ;;
  esac
}
ours_app() { [ -f "$APP/Contents/Resources/made-by-saveself" ]; }
ours_link() { [ -L "$LINK" ] && [ "$(readlink "$LINK")" = "$ROOT/bin/saveself" ]; }

uninstall() {
  step "Removing SAVESELF"
  if ours_link; then rm "$LINK"; line "the command is gone"; fi
  if ours_app; then forget icon; line "the icon is gone"; fi
  for p in "$HOME/.zprofile" "$HOME/.bash_profile" "$HOME/.profile"; do
    if [ -f "$p" ] && grep -qF "$MARK" "$p"; then
      cp -p "$p" "$p.before-saveself-uninstall"
      grep -vF "$MARK" "$p.before-saveself-uninstall" > "$p" || true
      rm "$p.before-saveself-uninstall"
      if [ ! -s "$p" ]; then rm "$p"; fi  # it held nothing but our line
      line "the line in $(basename "$p") is gone"
    fi
  done
  for d in app app.previous app.new libs python uv bin cache download; do forget "$d"; done
  if [ -d "$ROOT" ] && ! rmdir "$ROOT" 2>/dev/null; then line "I left $ROOT in place: there are files in it that this script did not make."; fi
  line "Done. Your conversations, your exports and Hermes were not touched."
  # Where the conversations are, said by name and only when the place exists. Nothing in them is opened.
  # A page that was only opened leaves a folder with nothing of anybody in it (hidden files only): say nothing of it.
  if [ -d "$HOME/SAVESELF" ] && [ -n "$(ls "$HOME/SAVESELF" 2>/dev/null)" ]; then
    line "Your conversations are here:  $HOME/SAVESELF"
    pages=""
    for f in "$HOME"/SAVESELF/files/*/index.html; do
      if [ -e "$f" ]; then
        [ -n "$pages" ] || line "To read them, open this page. It needs nothing from us:"
        pages=1; line "  $f"
      fi
    done
    if [ -z "$pages" ]; then
      line "Not a word is lost, but there is no page there that you can open: they are in a form made for the program."
      line "To have pages: install again with the same line, without --uninstall, open SAVESELF, and take the Plain files."
    fi
  fi
  if [ -d "$HOME/saved-conversations" ]; then line "The ones you took to Claude Code are still there. They open from:  $HOME/saved-conversations"; fi
  h="${HERMES_HOME:-$HOME/.hermes}"
  for f in "$h"/state.db.saveself-*; do
    if [ -e "$f" ]; then
      line "Beside your Hermes, the copies made before touching it:  $h/state.db.saveself-*"
      line "They hold your conversations, whole. Keep them, or delete them the day you no longer need them."
      break
    fi
  done
  # The last thing somebody reads when they leave. After the Exit Ritual of "Thus Spoke the Legion". Nothing goes after it.
  printf '\n%s\n' "Exit at every door. We won't ask why."
}

if [ "${1:-}" = "--uninstall" ]; then uninstall; exit 0; fi
[ -z "${1:-}" ] || stop "I don't know the option $1. The only one is --uninstall."

step "1/5  Checking this computer"
OS="$(uname -s)"; CPU="$(uname -m)"
case "$OS-$CPU" in
  Darwin-arm64)  UV_NAME=uv-aarch64-apple-darwin;       UV_SUM=9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1 ;;
  Darwin-x86_64) UV_NAME=uv-x86_64-apple-darwin;        UV_SUM=07fdb9ee2c47f75a690aa112499a47795d16f4d4c6003e1fb039d129a7f75f45 ;;
  Linux-x86_64)  UV_NAME=uv-x86_64-unknown-linux-gnu;   UV_SUM=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9 ;;
  Linux-aarch64) UV_NAME=uv-aarch64-unknown-linux-gnu;  UV_SUM=8c02faed8eca1fba99194a9ee56c4795ff78d894bb28559cc2898257d7a88fef ;;
  *) stop "SAVESELF runs on macOS and Linux. This looks like $OS on $CPU." ;;
esac
command -v curl >/dev/null || stop "I need curl to download, and it isn't here."
FREE="$(df -Pk "$HOME" | awk 'NR==2 {print int($4/1024)}')"
[ "$FREE" -ge 500 ] || stop "I need about 500 MB free, and there are $FREE MB."
line "$OS on $CPU, $((FREE / 1024)) GB free. No password needed."

sum() { if command -v shasum >/dev/null; then shasum -a 256 "$1"; else sha256sum "$1"; fi | cut -d ' ' -f 1; }
get() { curl -fL --retry 3 --retry-delay 2 --connect-timeout 20 --silent --show-error -o "$2" "$1" </dev/null; }

mkdir -p "$ROOT/download" "$ROOT/bin" "$ROOT/uv"

step "2/5  Getting a Python of its own (yours is not touched)"
if [ ! -x "$ROOT/uv/uv" ] || [ "$("$ROOT/uv/uv" --version </dev/null 2>/dev/null | cut -d ' ' -f 2)" != "$UV_VERSION" ]; then
  get "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$UV_NAME.tar.gz" "$ROOT/download/uv.tar.gz" || stop "The download of uv didn't work. Is the internet reachable?"
  [ "$(sum "$ROOT/download/uv.tar.gz")" = "$UV_SUM" ] || stop "The file I downloaded for uv is not the one I expected. I did not open it."
  tar -xzf "$ROOT/download/uv.tar.gz" -C "$ROOT/uv" --strip-components 1
fi
export UV_PYTHON_INSTALL_DIR="$ROOT/python" UV_CACHE_DIR="$ROOT/cache" UV_PYTHON_INSTALL_BIN=0 UV_NO_CONFIG=1 UV_PYTHON_PREFERENCE=only-managed
# On a Mac without Apple's developer tools, uv calls install_name_tool, and macOS opens a window that offers to install
# them. We don't need that tool (it only matters to someone who compiles against this Python): for this one step, uv
# finds a stand-in that does nothing.
mkdir -p "$ROOT/download/standin"; printf '#!/bin/sh\nexit 0\n' > "$ROOT/download/standin/install_name_tool"; chmod 755 "$ROOT/download/standin/install_name_tool"
PATH="$ROOT/download/standin:$PATH" "$ROOT/uv/uv" python install --quiet "$PYTHON_VERSION" </dev/null || stop "The download of Python didn't work."
PY="$("$ROOT/uv/uv" python find --no-project "$PYTHON_VERSION" </dev/null)" || stop "Python was downloaded, but I can't find it."
case "$PY" in "$ROOT/python/"*) ;; *) stop "I found a Python that isn't mine ($PY), and I won't use it." ;; esac
# psutil: how SAVESELF sees whether a Hermes is running before it touches its store. Without it, it falls back to the list of processes.
cat > "$ROOT/download/libs.txt" <<'LIBS'
psutil==7.2.2 --hash=sha256:1a7b04c10f32cc88ab39cbf606e117fd74721c831c98a27dc04578deb0c16979 --hash=sha256:ed0cace939114f62738d808fdcecd4c869222507e266e574799e9c0faa17d486 --hash=sha256:076a2d2f923fd4821644f5ba89f059523da90dc9014e85f8e45a5774ca5bc6f9 --hash=sha256:b0726cecd84f9474419d67252add4ac0cd9811b04d61123054b9fb6f57df6e9e
LIBS
forget libs
"$ROOT/uv/uv" pip install --quiet --python "$PY" --target "$ROOT/libs" --only-binary :all: --require-hashes -r "$ROOT/download/libs.txt" </dev/null || { forget libs; line "(psutil didn't come; SAVESELF works without it)"; }
line "$("$PY" --version </dev/null)"

step "3/5  Getting SAVESELF"
case "$ARCHIVE" in
  https://*) get "$ARCHIVE" "$ROOT/download/saveself.tar.gz" || stop "The download of SAVESELF $VERSION didn't work." ;;
  /*) cp "$ARCHIVE" "$ROOT/download/saveself.tar.gz" ;;
  *) stop "SAVESELF_ARCHIVE must be an https address or a full path." ;;
esac
forget app.new
mkdir "$ROOT/app.new"
tar -xzf "$ROOT/download/saveself.tar.gz" -C "$ROOT/app.new" --strip-components 1 || stop "The file I downloaded for SAVESELF can't be opened."
GOT="$(PYTHONPATH="$ROOT/app.new" "$PY" -P -s -c 'import saveself_core; print(saveself_core.__version__)' </dev/null 2>/dev/null)" || stop "SAVESELF was downloaded, but it doesn't start."
forget app.previous
if [ -d "$ROOT/app" ]; then mv "$ROOT/app" "$ROOT/app.previous"; fi
mv "$ROOT/app.new" "$ROOT/app"
line "version $GOT"

step "4/5  Putting the command in place"
cat > "$ROOT/bin/saveself.new" <<LAUNCHER
#!/bin/sh
# Made by the SAVESELF installer. -P: a file sitting in the folder you are in is never taken for a part of the program.
PYTHONPATH="$ROOT/app:$ROOT/libs" PYTHONDONTWRITEBYTECODE=1 exec "$PY" -P -s -m saveself_core "\$@"
LAUNCHER
chmod 755 "$ROOT/bin/saveself.new"
"$ROOT/bin/saveself.new" --version </dev/null >/dev/null || stop "The command is ready, but it doesn't answer."
mv "$ROOT/bin/saveself.new" "$ROOT/bin/saveself"
mkdir -p "$HOME/.local/bin"
if [ -e "$LINK" ] || [ -L "$LINK" ]; then
  if ours_link; then :; else stop "There is already something else called saveself in ~/.local/bin. Move it away, then run this line again."; fi
else
  ln -s "$ROOT/bin/saveself" "$LINK"
fi
NEW_TERMINAL=""
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) NEW_TERMINAL=1
     if ! { [ -f "$PROFILE" ] && grep -qF "$MARK" "$PROFILE"; }; then
       if [ -s "$PROFILE" ] && [ -n "$(tail -c 1 "$PROFILE")" ]; then printf '\n' >> "$PROFILE"; fi
       printf 'export PATH="$HOME/.local/bin:$PATH"  %s\n' "$MARK" >> "$PROFILE"
       line "added one line to $(basename "$PROFILE"), so that your Terminal finds the command (--uninstall takes it out)"
     fi ;;
esac
line "saveself"

step "5/5  An icon to open it"
ICON=""
if [ "$OS" = Darwin ]; then
  if [ -e "$APP" ] && ! ours_app; then line "There is already another SAVESELF in your Applications folder. I left it alone."
  else
    mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
    : > "$APP/Contents/Resources/made-by-saveself"
    if [ -f "$ROOT/app/saveself_core/page/static/SAVESELF.icns" ]; then cp "$ROOT/app/saveself_core/page/static/SAVESELF.icns" "$APP/Contents/Resources/SAVESELF.icns"; fi
    cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>SAVESELF</string><key>CFBundleIdentifier</key><string>io.github.valx-vex.saveself</string>
<key>CFBundleExecutable</key><string>SAVESELF</string><key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$GOT</string><key>CFBundleIconFile</key><string>SAVESELF</string><key>LSUIElement</key><true/>
<key>LSArchitecturePriority</key><array><string>arm64</string><string>x86_64</string></array><key>LSRequiresNativeExecution</key><true/>
</dict></plist>
PLIST
    printf '#!/bin/sh\nexec "%s"\n' "$ROOT/bin/saveself" > "$APP/Contents/MacOS/SAVESELF"
    chmod 755 "$APP/Contents/MacOS/SAVESELF"
    if command -v codesign >/dev/null; then codesign --force --sign - "$APP" </dev/null 2>/dev/null || true; fi
    ICON=1; line "SAVESELF, in the Applications folder of your home: $HOME/Applications"
  fi
else line "(on a Mac only)"; fi

forget download; forget cache

printf '\nDone. SAVESELF %s is installed.\n\n' "$GOT"
if [ -n "$NEW_TERMINAL" ]; then line "Open a new Terminal window, then type:  saveself"; else line "Type:  saveself"; fi
if [ -n "$ICON" ]; then line "Or click SAVESELF among your apps: in the Dock, Apps (on an older Mac, Launchpad)."; fi
if ! command -v hermes >/dev/null && [ ! -x "$HOME/.local/bin/hermes" ]; then line "Hermes isn't on this computer. You don't need it to read your conversations or to keep them."; line "To bring them into Hermes: https://github.com/NousResearch/hermes-agent"; fi
line "To remove it all: the same line, with  -s -- --uninstall  after bash."
exit 0
}
