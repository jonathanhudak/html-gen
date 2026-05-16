#!/usr/bin/env bash
# install.sh — install html-gen CLI and copy default themes
set -e

THEMES_DIR="$HOME/.config/html-gen/themes"
BIN_DIR="$HOME/.local/bin"

# Install Python deps
pip install markdown --quiet

# Install the CLI
mkdir -p "$BIN_DIR"
cp html_gen.py "$BIN_DIR/html-gen"
chmod +x "$BIN_DIR/html-gen"

# Copy themes (skip existing so user edits are preserved)
mkdir -p "$THEMES_DIR"
for f in themes/*.json; do
  name=$(basename "$f")
  if [ ! -f "$THEMES_DIR/$name" ]; then
    cp "$f" "$THEMES_DIR/$name"
    echo "installed theme: $name"
  else
    echo "skipped (exists): $name"
  fi
done

echo ""
echo "html-gen installed to $BIN_DIR/html-gen"
echo "Themes at $THEMES_DIR"
echo ""
echo "Make sure $BIN_DIR is in your PATH."
echo "Usage: html-gen <session-dir> [--theme ezekiel]"
