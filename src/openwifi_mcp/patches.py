"""patches MCP server — search + triage + backport via openwifi-kernel-patches.

Bundles Claude's access to:
  - Full-text FTS5 search over the linux-wireless mailing list mirror
  - LLM-driven triage that returns candidate patches + explanations
  - Backport helpers (git am -3 with a dry-run mode by default)

The only mutating tool here is `patches_apply_backport`. It commits to a
git tree. Claude should always run `patches_dry_run_backport` first and
show the user the plan.
"""

from __future__ import annotations

import json
import re
import time

import httpx
from fastmcp import FastMCP

from .common import UpstreamUnavailable, env, http_get, http_post_json


server = FastMCP("openwifi-patches")


def _base() -> str:
    url = env("PATCH_SEARCH_URL")
    if not url:
        raise RuntimeError(
            "PATCH_SEARCH_URL not set. Point it at your openwifi-kernel-patches "
            "instance, e.g. http://10.0.127.240:20503"
        )
    return url.rstrip("/")


@server.tool()
def patches_stats() -> dict:
    """DB stats — total messages indexed, date range, whether the local
    LLM is available for query expansion."""
    try:
        return http_get(f"{_base()}/api/stats")
    except UpstreamUnavailable as e:
        return {"error": str(e)}


@server.tool()
def patches_search(
    query: str,
    subject_prefix: str | None = None,
    author: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 20,
    sort: str = "rank",
) -> dict:
    """Full-text search over linux-wireless. Each hit is tagged with an
    OpenWiFi relevance score (HIGH/MEDIUM/LOW/n/a) and the list of OEM
    boards likely affected (Edgecore, CIG, Yuncore, CyberTAN).

    Args:
        query: FTS5 syntax. Bare hardware family tokens like `mt79` or
               `ath11` auto-expand to prefix matches.
        subject_prefix: Filter by driver family: `ath11k`, `mt76`,
                        `mac80211`, etc.
        author: Substring match on From: (name or email).
        since / until: YYYY-MM-DD bounds on Date:.
        limit: 1-200.
        sort: "rank" (relevance) / "date_desc" (newest) / "date_asc".
    """
    params: dict = {"q": query, "limit": limit, "sort": sort}
    if subject_prefix: params["prefix"] = subject_prefix
    if author:         params["author"] = author
    if since:          params["since"] = since
    if until:          params["until"] = until
    try:
        return http_get(f"{_base()}/api/search", params=params)
    except UpstreamUnavailable as e:
        return {"error": str(e), "hits": []}


@server.tool()
def patches_get(message_id: str) -> str:
    """Return the full raw RFC 5322 body of a message by its Message-ID.
    Used to inspect the patch diff, review the commit message, and
    prepare for backport."""
    try:
        with httpx.Client(timeout=30.0) as c:
            r = c.get(f"{_base()}/api/show/{message_id.strip('<>').strip()}")
            r.raise_for_status()
            return r.text
    except httpx.HTTPError as e:
        return f"error: {e}"


@server.tool()
def patches_expand_query(symptom: str) -> dict:
    """Turn a natural-language bug description into an FTS5 boolean
    query using the local LLM. Useful to preview what the LLM will
    generate before running a full triage.

    Args:
        symptom: Natural-language description.
    """
    try:
        return http_post_json(f"{_base()}/api/expand",
                              {"query": symptom}, timeout=90.0)
    except UpstreamUnavailable as e:
        return {"error": str(e)}


@server.tool()
def patches_triage(
    symptom: str = "",
    ticket: str = "",
    top_n: int = 5,
) -> dict:
    """Full triage pipeline: LLM query expansion, patch search with
    OpenWiFi relevance scoring, per-hit "how this might help" note,
    and a parallel search over the ticket DB for similar past tickets.

    Runs as a streamed SSE response upstream; we accumulate here into
    a single dict. Total wall time 30-120s depending on top_n.

    Provide EITHER `symptom` (free text) OR `ticket` (WIFI-NNNNN key).

    Returns a dict with:
      expanded    — the FTS5 query the LLM generated
      hits        — ranked patch candidates with per-hit explanations
      tickets     — similar past tickets from the ticket DB
      ticket      — source ticket details (only when ticket= was given)
    """
    body: dict = {"top_n": max(1, min(top_n, 15))}
    if ticket.strip():
        body["ticket"] = ticket.strip().upper()
    elif symptom.strip():
        body["symptom"] = symptom.strip()
    else:
        return {"error": "provide symptom or ticket"}

    result: dict = {"expanded": None, "hits": [], "tickets": None,
                    "ticket": None, "elapsed_ms": 0}
    hit_index: dict[str, dict] = {}
    t0 = time.time()

    try:
        with httpx.Client(timeout=180.0) as c:
            with c.stream("POST", f"{_base()}/api/triage",
                          json=body,
                          headers={"Accept": "text/event-stream"}) as r:
                r.raise_for_status()
                buf = ""
                for chunk in r.iter_text():
                    buf += chunk
                    while "\n\n" in buf:
                        raw, buf = buf.split("\n\n", 1)
                        m_ev = re.search(r"^event:\s*(\S+)", raw, re.MULTILINE)
                        m_da = re.search(r"^data:\s*(.+)$", raw,
                                         re.MULTILINE | re.DOTALL)
                        if not m_ev or not m_da:
                            continue
                        event = m_ev.group(1)
                        data = json.loads(m_da.group(1))
                        if event == "ticket":
                            result["ticket"] = data
                        elif event == "expanded":
                            result["expanded"] = data.get("query")
                            result["expand_model"] = data.get("model")
                            result["expand_ms"] = data.get("elapsed_ms")
                        elif event == "hits":
                            for h in data.get("hits", []):
                                # add placeholder for explanation
                                h["explanation"] = None
                                hit_index[h["message_id"]] = h
                            result["hits"] = list(hit_index.values())
                            result["fts_query"] = data.get("fts_query")
                        elif event == "explanation":
                            mid = data.get("message_id")
                            if mid in hit_index:
                                hit_index[mid]["explanation"] = data.get("text")
                        elif event == "tickets":
                            result["tickets"] = data
                        elif event == "error":
                            result["error"] = data
                            return result
                        elif event == "done":
                            result["elapsed_ms"] = data.get("elapsed_ms")
                            return result
    except httpx.HTTPError as e:
        result["error"] = f"triage upstream failed: {e}"

    result["elapsed_ms"] = int((time.time() - t0) * 1000)
    return result


@server.tool()
def patches_dry_run_backport(message_id: str, tree: str) -> dict:
    """Verify that a patch from the local mirror can plausibly be
    applied to a git working tree. Does NOT actually modify the tree —
    checks that the message exists, the tree is a git repo, and the
    tree is clean.

    Args:
        message_id: RFC 2822 Message-ID (from a search hit).
        tree: Absolute path to a git working tree. On the build host
              those live under /mnt/storage/Claude-OpenWiFi/checkouts/.
    """
    try:
        return http_post_json(f"{_base()}/api/backport", {
            "message_id": message_id.strip("<>").strip(),
            "tree": tree,
            "dry_run": True,
        })
    except UpstreamUnavailable as e:
        return {"error": str(e)}


@server.tool()
def patches_apply_backport(message_id: str, tree: str) -> dict:
    """MUTATING — run `git am -3` for the message into the target tree.
    Writes a commit on success. On conflict, auto-aborts so the tree
    isn't left half-applied and returns a list of conflicting files
    plus a suggested next step.

    Always run patches_dry_run_backport() first and confirm with the
    user before calling this.

    Args:
        message_id: from a search or triage hit.
        tree: absolute path to a git working tree.
    """
    try:
        return http_post_json(f"{_base()}/api/backport", {
            "message_id": message_id.strip("<>").strip(),
            "tree": tree,
            "dry_run": False,
        })
    except UpstreamUnavailable as e:
        return {"error": str(e)}


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
