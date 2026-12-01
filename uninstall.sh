#!/usr/bin/env bash
set -euo pipefail
pkill -f "meeting-blackout/venv/bin/meeting-blackout" || true
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/meeting-blackout.desktop"
rm -f "$HOME/.local/bin/meeting-blackout"
rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/meeting-blackout"
echo "Removed. Config and sign-in remain in ~/.config/meeting-blackout (delete it to forget everything)."
