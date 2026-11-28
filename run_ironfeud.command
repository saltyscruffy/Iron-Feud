#!/bin/bash
# Iron Feud for macOS: double-click this file in Finder to start the game.
# (The first time, macOS may block it: right-click it, choose Open, then Open again.)
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then
  python3 ironfeud.py "$@"
else
  echo "Iron Feud needs Python 3, which isn't installed yet."
  echo "Get it free from https://www.python.org/downloads/macos/ and then double-click this file again."
  read -r -p "Press Return to close."
fi
