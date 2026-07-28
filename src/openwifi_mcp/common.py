"""Shared helpers for the three MCP servers."""

from __future__ import annotations

import os
import subprocess
from typing import Any

import httpx


class UpstreamUnavailable(RuntimeError):
    """The wrapped service (ticket-index / patch-mirror / build host) is
    not reachable. Raised by our thin HTTP wrappers so tools can return
    a helpful message instead of a 500."""


def http_get(url: str, *, params: dict | None = None,
             timeout: float = 30.0) -> Any:
    try:
        with httpx.Client(timeout=timeout) as c:
            r = c.get(url, params=params)
            r.raise_for_status()
            return r.json()
    except httpx.HTTPError as e:
        raise UpstreamUnavailable(f"GET {url}: {e}") from e


def http_post_json(url: str, body: dict, *,
                   timeout: float = 60.0) -> Any:
    try:
        with httpx.Client(timeout=timeout) as c:
            r = c.post(url, json=body)
            r.raise_for_status()
            return r.json()
    except httpx.HTTPError as e:
        raise UpstreamUnavailable(f"POST {url}: {e}") from e


def http_get_text(url: str, *, timeout: float = 60.0) -> str:
    try:
        with httpx.Client(timeout=timeout) as c:
            r = c.get(url)
            r.raise_for_status()
            return r.text
    except httpx.HTTPError as e:
        raise UpstreamUnavailable(f"GET {url}: {e}") from e


def run_local(cmd: list[str], *, cwd: str | None = None,
              timeout: float = 60.0) -> dict:
    """Run a local shell command. Returns {rc, stdout, stderr}."""
    try:
        p = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
        )
        return {"rc": p.returncode, "stdout": p.stdout, "stderr": p.stderr}
    except subprocess.TimeoutExpired as e:
        return {"rc": -1, "stdout": e.stdout or "", "stderr": f"timeout after {timeout}s"}
    except FileNotFoundError as e:
        return {"rc": -1, "stdout": "", "stderr": str(e)}


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()
