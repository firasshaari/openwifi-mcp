"""openwifi-mcp — MCP servers for interactive OpenWiFi triage inside
Claude Code.

Three servers:
  jira    — read-only lookup of Jira tickets via openwifi-ticket-index
  patches — search + triage + backport via openwifi-kernel-patches
  build   — make build/status/tail/deploy via Claude-OpenWiFi
"""

from __future__ import annotations

import os
from pathlib import Path


def _load_env(path: Path) -> None:
    """Minimal .env parser. Never overrides an already-set variable."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        os.environ.setdefault(key, val)


# Load .env from the parent of the package if present. Users can also
# just export the env vars before running.
_here = Path(__file__).resolve()
for candidate in [
    _here.parent.parent.parent / ".env",
    Path.home() / ".openwifi-mcp.env",
]:
    _load_env(candidate)
