"""build MCP server — wraps Claude-OpenWiFi's `make build/status/tail/
fetch/deploy` from within a Claude Code session.

Runs `make -C $CLAUDE_OPENWIFI_ROOT ...` LOCALLY on the Mac. The make
targets then SSH to the build host — that logic already lives in
Claude-OpenWiFi's scripts. We reuse it verbatim; no new orchestration.

Mutating tools:
  build_start   — kicks off a build (long-running, non-blocking)
  build_deploy  — sysupgrades a real AP
Both should be paired with a user-visible confirmation before Claude
calls them. See Phase 6 for permission modes.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastmcp import FastMCP

from .common import env, run_local


server = FastMCP("openwifi-build")


def _root() -> Path:
    p = env("CLAUDE_OPENWIFI_ROOT")
    if not p:
        raise RuntimeError(
            "CLAUDE_OPENWIFI_ROOT not set. Point it at your Claude-OpenWiFi "
            "checkout, e.g. /Users/you/Documents/80211Networks/Claude-OpenWiFi"
        )
    root = Path(p).expanduser()
    if not (root / "Makefile").exists():
        raise RuntimeError(f"no Makefile at {root}. Wrong CLAUDE_OPENWIFI_ROOT?")
    return root


@server.tool()
def build_help() -> str:
    """Print Claude-OpenWiFi's make help — the list of available build
    targets and their expected arguments. Use this before calling any
    other build tool if you're unsure of the syntax."""
    return run_local(["make", "help"], cwd=str(_root()), timeout=15.0)["stdout"]


@server.tool()
def build_status() -> dict:
    """Show running builds and recently-finished artifacts. Includes
    per-build tags (used with build_tail / build_fetch / build_deploy)."""
    r = run_local(["make", "status"], cwd=str(_root()), timeout=30.0)
    return r


@server.tool()
def build_start(branch: str, target: str, pr: str = "") -> dict:
    """MUTATING — start a wlan-ap build.

    Every build parameter is explicit; nothing is defaulted. The build
    runs on the build host over SSH and takes 30-90 minutes. This tool
    returns as soon as the build is launched — poll with build_status
    or build_tail(tag) to track progress.

    Args:
        branch:  wlan-ap branch, e.g. "main" / "stable-4.2.4" / "v4.2.4".
        target:  yuncore_ax820 / yuncore_fap655 / edgecore_eap101 /
                 edgecore_eap105 / cig_wf196 / …
        pr:      Optional wlan-ap PR number to cherry-pick.
    """
    cmd = ["make", "build", f"BRANCH={branch}", f"TARGET={target}"]
    if pr:
        cmd.append(f"PR={pr}")
    return run_local(cmd, cwd=str(_root()), timeout=120.0)


@server.tool()
def build_tail(tag: str, lines: int = 60) -> str:
    """Show the tail of a build log. Use the tag returned by build_start
    or listed in build_status."""
    r = run_local(["make", "tail", f"TAG={tag}"], cwd=str(_root()),
                  timeout=30.0)
    return r.get("stdout") or "\n".join(
        [f"rc={r.get('rc')}", "stderr:", r.get("stderr", "")])


@server.tool()
def build_fetch(tag: str) -> dict:
    """Copy build artifacts (kernel + userspace image + build metadata)
    back to the Mac under Claude-OpenWiFi/artifacts/<tag>/. Non-mutating
    on the build host; only touches local disk."""
    return run_local(["make", "fetch", f"TAG={tag}"], cwd=str(_root()),
                     timeout=300.0)


@server.tool()
def build_deploy(tag: str, ap: str, confirm: bool = False) -> dict:
    """MUTATING — sysupgrade a real access point with the image built
    under `tag`. This is destructive: it reflashes the AP's firmware
    and reboots it. Only call after the user has explicitly agreed.

    Args:
        tag:      A tag from build_status / build_fetch.
        ap:      AP management IP address (e.g. "10.0.127.213").
        confirm: Must be True to proceed. If False, returns a preview.
    """
    if not confirm:
        return {
            "preview": True,
            "message": (
                f"Would sysupgrade {ap} with the {tag} image. "
                "Re-call with confirm=True after user approval."
            ),
        }
    return run_local(
        ["make", "deploy", f"TAG={tag}", f"AP={ap}"],
        cwd=str(_root()),
        timeout=600.0,
    )


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
