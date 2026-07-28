"""jira MCP server — read-only Jira access via openwifi-ticket-index.

The ticket-index already handles Atlassian auth and stores tickets
locally. This server is a thin adapter so Claude can call the tools by
name during a conversation.

All operations are READ-ONLY by design. Any writes to Jira (comments,
status changes) still happen through the Jira UI or a future dedicated
write server.
"""

from __future__ import annotations

from fastmcp import FastMCP

from .common import UpstreamUnavailable, env, http_get


server = FastMCP("openwifi-jira")


def _base() -> str:
    url = env("TICKET_INDEX_URL")
    if not url:
        raise RuntimeError(
            "TICKET_INDEX_URL not set. Point it at your openwifi-ticket-index "
            "instance, e.g. http://10.0.127.240:20504"
        )
    return url.rstrip("/")


@server.tool()
def jira_list_releases() -> dict:
    """List all synced Jira fixVersions in the local ticket-index, with
    ticket counts. Use this to know which releases the local DB covers
    before asking about a specific ticket."""
    try:
        s = http_get(f"{_base()}/api/stats")
    except UpstreamUnavailable as e:
        return {"error": str(e), "releases": []}
    return {
        "total_tickets": s.get("tickets", 0),
        "releases": s.get("releases", []),
    }


@server.tool()
def jira_search_tickets(
    query: str = "",
    fix_version: str | None = None,
    status: str | None = None,
    assignee: str | None = None,
    limit: int = 20,
    sort: str = "rank",
) -> dict:
    """Full-text search over the local ticket-index. Supports FTS5 syntax
    (AND, OR, NOT, quoted phrases, column: syntax). Use this to look up
    similar past tickets or filter by release/status/assignee.

    Args:
        query: FTS5 query. Empty = list all filtered tickets.
        fix_version: Jira fixVersion ID (e.g. "10416" for 4.2-LTS).
        status: Exact status name ("Open", "In Progress", "Resolved", ...).
        assignee: Substring match on assignee display name or email.
        limit: Max results (1-200).
        sort: "rank" (relevance) or "date" (newest first).
    """
    params: dict = {"q": query, "limit": limit, "sort": sort}
    if fix_version: params["fix_version"] = fix_version
    if status:      params["status"] = status
    if assignee:    params["assignee"] = assignee
    try:
        r = http_get(f"{_base()}/api/tickets", params=params)
    except UpstreamUnavailable as e:
        return {"error": str(e), "hits": []}
    return r


@server.tool()
def jira_get_ticket(key: str) -> dict:
    """Return the full local mirror of a ticket: summary, description,
    every comment, every attachment (with `text_indexed` flag), every
    linked issue (blocks/blocked-by/relates), every cross-reference
    extracted from ticket text (wlan-ap PRs, wlan-ap commits, JFrog
    build artifacts, lore.kernel.org patch URLs), and the changelog.

    Args:
        key: Ticket key like "WIFI-15461".
    """
    try:
        r = http_get(f"{_base()}/api/tickets/{key.strip().upper()}")
    except UpstreamUnavailable as e:
        return {"error": str(e)}
    return r


@server.tool()
def jira_get_attachment_text(attachment_id: str) -> str:
    """Return the full text content of an indexed attachment (logs,
    JSON configs, uCentral state dumps). Returns an error string for
    binary attachments (screenshots, PDFs) — those aren't indexed."""
    try:
        text = http_get(f"{_base()}/api/attachments/{attachment_id}",
                        timeout=15.0)
    except UpstreamUnavailable as e:
        return f"error: {e}"
    if isinstance(text, dict):
        return f"error: attachment not indexed. {text.get('detail','')}"
    return text  # type: ignore[return-value]


@server.tool()
def jira_ticket_similar(anchor: str, limit: int = 10) -> dict:
    """Find similar past tickets. `anchor` can be either a ticket key
    (uses its summary + description as the query) or a free-text
    symptom.

    Args:
        anchor: "WIFI-NNNNN" or a natural-language symptom.
        limit: Max results.
    """
    key = anchor.strip().upper()
    if key.startswith("WIFI-") and key.replace("WIFI-", "").isdigit():
        try:
            t = http_get(f"{_base()}/api/tickets/{key}")
        except UpstreamUnavailable as e:
            return {"error": str(e), "hits": []}
        q = ((t.get("summary") or "") + " " +
             (t.get("description") or "")[:1000]).strip()
        exclude = key
    else:
        q = anchor
        exclude = None
    r = jira_search_tickets(q, limit=limit + 1)
    if exclude:
        r["hits"] = [h for h in r.get("hits", [])
                     if (h.get("key") or "").upper() != exclude][:limit]
        r["total_returned"] = len(r["hits"])
    return r


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
