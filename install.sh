#!/usr/bin/env bash
# Install meeting-blackout into its own venv and start it at every login.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${XDG_DATA_HOME:-$HOME/.local/share}/meeting-blackout"
VENV="$PREFIX/venv"
BIN="$VENV/bin/meeting-blackout"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/meeting-blackout/config.toml"

echo "==> Creating virtualenv in $VENV"
python3 -m venv "$VENV"
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet "$HERE"

echo "==> Installing autostart entry"
mkdir -p "$AUTOSTART_DIR"
sed "s|@EXEC@|$BIN|" "$HERE/packaging/meeting-blackout.desktop" > "$AUTOSTART_DIR/meeting-blackout.desktop"

mkdir -p "$HOME/.local/bin"
ln -sf "$BIN" "$HOME/.local/bin/meeting-blackout"

# Writes a default config if none exists.
"$BIN" --version >/dev/null
"$VENV/bin/python" -c "from meeting_blackout.config import ensure_config_file; ensure_config_file()"

if ! grep -Eq '^client_id *= *"[^"]+"' "$CONFIG"; then
    cat <<MSG

==> Almost done. Set client_id in:
      $CONFIG
    (see README.md, "Register the app"), then run:
      meeting-blackout login
      meeting-blackout &        # or log out and back in
MSG
    exit 0
fi

if [ ! -f "${XDG_CONFIG_HOME:-$HOME/.config}/meeting-blackout/token_cache.bin" ]; then
    "$BIN" login
fi

echo "==> Starting meeting-blackout"
nohup "$BIN" >/dev/null 2>&1 &
echo "Done. It will also start automatically at every login."
