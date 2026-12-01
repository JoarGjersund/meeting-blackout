#!/usr/bin/env bash
# Per-user install from source (no root needed), for systems where the .deb
# doesn't fit. On Ubuntu/Debian prefer: sudo apt install ./meeting-blackout_*.deb
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${XDG_DATA_HOME:-$HOME/.local/share}/meeting-blackout"
VENV="$PREFIX/venv"
BIN="$VENV/bin/meeting-blackout"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"

echo "==> Creating virtualenv in $VENV"
python3 -m venv "$VENV"
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet "$HERE"

echo "==> Installing autostart entry"
mkdir -p "$AUTOSTART_DIR"
sed "s|@EXEC@|$BIN|" "$HERE/packaging/meeting-blackout.desktop.in" > "$AUTOSTART_DIR/meeting-blackout.desktop"

mkdir -p "$HOME/.local/bin"
ln -sf "$BIN" "$HOME/.local/bin/meeting-blackout"

echo "==> Starting meeting-blackout (it asks for your calendar link on first run)"
nohup "$BIN" >/dev/null 2>&1 &
echo "Done. It will also start automatically at every login."
