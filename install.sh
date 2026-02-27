#!/bin/bash
# install.sh — wires claude-tools into ~/.claude via per-file symlinks
# Safe to run multiple times; will not touch files it doesn't own.

set -e
REPO="$(cd "$(dirname "$0")" && pwd)"

echo "==> Linking commands into ~/.claude/commands/"
mkdir -p ~/.claude/commands
for f in "$REPO/commands/"*.md; do
  ln -sf "$f" ~/.claude/commands/$(basename "$f")
  echo "    linked: $(basename "$f")"
done

echo "==> Linking MCP servers into ~/.claude/mcp-servers/"
mkdir -p ~/.claude/mcp-servers
ln -sf "$REPO/mcp-servers/google-services" ~/.claude/mcp-servers/google-services
echo "    linked: google-services"

echo "==> Setting up Python venv for google-services"
GDIR="$REPO/mcp-servers/google-services"
if [ ! -d "$GDIR/.venv" ]; then
  python3.13 -m venv "$GDIR/.venv"
  "$GDIR/.venv/bin/pip" install --quiet -r "$GDIR/requirements.txt"
  echo "    venv created and packages installed"
else
  echo "    venv already exists, skipping"
fi

echo "==> Registering MCP server with Claude Code"
claude mcp remove google-services 2>/dev/null || true
claude mcp add --scope user google-services \
  "$GDIR/.venv/bin/python" \
  -- "$GDIR/server.py"
echo "    registered: google-services"

echo ""
echo "Done! Next steps:"
echo "  1. Add your client_secret.json to:"
echo "     $GDIR/credentials/"
echo "  2. Run the OAuth setup:"
echo "     $GDIR/.venv/bin/python $GDIR/setup.py"
echo "  3. Restart Claude Code"
