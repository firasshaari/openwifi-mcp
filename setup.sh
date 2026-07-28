#!/usr/bin/env bash
# openwifi-mcp — one-shot installer.
#
# Creates the Python venv, installs the package, and generates a
# ready-to-drop-in .mcp.json snippet in ./.mcp.snippet.json that you
# can copy into your Claude-OpenWiFi project's .mcp.json.
#
# Idempotent. Safe to re-run.

set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

echo "==> creating Python venv"
if [ ! -d .venv ]; then
    python3 -m venv .venv
fi
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -e .

echo "==> writing .mcp.snippet.json"
PY="$DIR/.venv/bin/python"

# Try to guess CLAUDE_OPENWIFI_ROOT / TICKET_INDEX_URL / PATCH_SEARCH_URL
DEFAULT_CLAUDE_OPENWIFI="${CLAUDE_OPENWIFI_ROOT:-}"
if [ -z "$DEFAULT_CLAUDE_OPENWIFI" ]; then
    for c in \
        "$HOME/Documents/80211Networks/Claude-OpenWiFi" \
        "$HOME/Claude-OpenWiFi" \
        "$(dirname "$DIR")/Claude-OpenWiFi"; do
        [ -f "$c/Makefile" ] && DEFAULT_CLAUDE_OPENWIFI="$c" && break
    done
fi

# TICKET_INDEX_URL / PATCH_SEARCH_URL: pick from .env if present, else defaults.
if [ -f "$DIR/.env" ]; then
    # shellcheck disable=SC1091
    . "$DIR/.env"
fi
TICKET_INDEX_URL="${TICKET_INDEX_URL:-http://10.0.127.240:20504}"
PATCH_SEARCH_URL="${PATCH_SEARCH_URL:-http://10.0.127.240:20503}"

cat > .mcp.snippet.json <<EOF
{
  "mcpServers": {
    "openwifi-jira": {
      "type": "stdio",
      "command": "$PY",
      "args": ["-m", "openwifi_mcp.jira"],
      "env": {
        "TICKET_INDEX_URL": "$TICKET_INDEX_URL"
      }
    },
    "openwifi-patches": {
      "type": "stdio",
      "command": "$PY",
      "args": ["-m", "openwifi_mcp.patches"],
      "env": {
        "PATCH_SEARCH_URL": "$PATCH_SEARCH_URL"
      }
    },
    "openwifi-build": {
      "type": "stdio",
      "command": "$PY",
      "args": ["-m", "openwifi_mcp.build"],
      "env": {
        "CLAUDE_OPENWIFI_ROOT": "$DEFAULT_CLAUDE_OPENWIFI"
      }
    }
  }
}
EOF

echo
echo "──────────────────────────────────────────────────────────────"
echo "Wrote $DIR/.mcp.snippet.json:"
cat .mcp.snippet.json
echo
echo "──────────────────────────────────────────────────────────────"
echo "Next: copy this into your Claude-OpenWiFi project's .mcp.json"
echo "(or paste into ~/.claude.json for user-scoped access)."
echo "Then restart Claude Code."
echo "──────────────────────────────────────────────────────────────"
