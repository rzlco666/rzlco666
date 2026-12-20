#!/usr/bin/env python3
"""Regenerate the "Recent GitHub Activity" section of README.md.

Reads the user's public GitHub events (merged/opened PRs and published
releases), keeps the 5 most recent, and rewrites the content between the
<!--START_SECTION:activity--> and <!--END_SECTION:activity--> markers.

Events are requested with per_page=100 and paginated up to GitHub's public
events limit (300 events / 30 days) until 5 qualifying items are found or
pages end, so PR/release events are not missed when earlier pages are
filled with PushEvents or other types.

Auth: GITHUB_TOKEN env var (in GitHub Actions this is the built-in token,
no extra secret needed). Without a token the unauthenticated rate limit
(60 requests/hour) applies — enough for a manual test run.

Usage: python3 scripts/update-activity.py   (run from the repo root)
Exit 0 when the file was updated, was already up to date, or no qualifying
public activity items were found (README left unchanged). Exit 1 on error
(markers missing, API/network failure).
"""

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None

USERNAME = "rzlco666"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
README = os.path.join(REPO_ROOT, "README.md")
START = "<!--START_SECTION:activity-->"
END = "<!--END_SECTION:activity-->"
MAX_ITEMS = 5
PER_PAGE = 100
# GitHub's user events API returns at most 300 events from the last 30 days.
MAX_EVENT_PAGES = 3


def _request_json(url, token):
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "rzlco666-profile-activity",
        },
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fetch_events(token):
    """Fetch public events, paging until MAX_ITEMS qualify or pages end."""
    events = []
    for page in range(1, MAX_EVENT_PAGES + 1):
        url = (
            f"https://api.github.com/users/{USERNAME}/events/public"
            f"?per_page={PER_PAGE}&page={page}"
        )
        page_events = _request_json(url, token)
        if not page_events:
            break
        events.extend(page_events)
        if len(build_items(events)) >= MAX_ITEMS:
            break
        if len(page_events) < PER_PAGE:
            break
    return events


# WIB (Asia/Jakarta, UTC+7) — README dates use WIB throughout. Prefer the
# IANA zone; fall back to a fixed +07:00 offset if tzdata is missing on
# the runner, so the conversion never silently becomes raw UTC.
if ZoneInfo is not None:
    try:
        WIB = ZoneInfo("Asia/Jakarta")
    except Exception:  # noqa: BLE001 - tzdata missing on the runner
        WIB = timezone(timedelta(hours=7))
else:
    WIB = timezone(timedelta(hours=7))

# Explicit English month abbreviations — strftime %b follows the runner
# locale and would break if the locale ever changed.
MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
             "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fmt_date(iso):
    # "2026-11-05T18:39:10Z" (UTC) -> "6 Nov 2026" (WIB).
    # The raw UTC timestamp must be converted first: events merged
    # 17:00-24:00 UTC land on 00:00-07:00 WIB the NEXT day, so formatting
    # UTC puts them a day early (PR #9 was listed as 5 Nov, it merged
    # 01:39 WIB 6 Nov).
    dt = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ")
    dt = dt.replace(tzinfo=timezone.utc).astimezone(WIB)
    return f"{dt.day} {MONTHS_EN[dt.month - 1]} {dt.year}"


def build_items(events):
    """Newest-first events -> up to MAX_ITEMS display lines.

    A PR that was both opened and merged shows once, as merged.
    """
    seen_prs = set()
    items = []
    for ev in events:
        etype = ev.get("type")
        payload = ev.get("payload", {})
        repo = ev.get("repo", {}).get("name", "")
        created = ev.get("created_at", "")
        if etype == "PullRequestEvent":
            pr = payload.get("pull_request") or {}
            action = payload.get("action")
            if action == "closed" and pr.get("merged"):
                action = "merged"
            if action not in ("merged", "opened"):
                continue
            number = pr.get("number")
            key = (repo, number)
            if key in seen_prs:
                continue
            seen_prs.add(key)
            emoji = "🎉" if action == "merged" else "💪"
            verb = "Merged PR" if action == "merged" else "Opened PR"
            url = pr.get("html_url") or f"https://github.com/{repo}/pull/{number}"
            items.append(
                f"{emoji} {verb} [#{number}]({url}) in "
                f"[{repo}](https://github.com/{repo}) — {fmt_date(created)}"
            )
        elif etype == "ReleaseEvent" and payload.get("action") == "published":
            rel = payload.get("release") or {}
            tag = rel.get("tag_name", "")
            url = rel.get("html_url") or f"https://github.com/{repo}/releases"
            items.append(
                f"🚀 Published release [{tag}]({url}) in "
                f"[{repo}](https://github.com/{repo}) — {fmt_date(created)}"
            )
        if len(items) >= MAX_ITEMS:
            break
    return items


def main():
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    try:
        events = fetch_events(token)
    except Exception as exc:  # noqa: BLE001 - surface any API failure plainly
        print(f"failed to fetch GitHub events: {exc}", file=sys.stderr)
        return 1
    items = build_items(events)
    if not items:
        print("no activity items found; leaving README unchanged")
        return 0
    lines = [f"{i}. {text}" for i, text in enumerate(items, 1)]
    new_block = START + "\n" + "\n".join(lines) + "\n" + END
    with open(README, encoding="utf-8") as f:
        content = f.read()
    if START not in content or END not in content:
        print("activity markers not found in README.md", file=sys.stderr)
        return 1
    before = content.split(START)[0]
    after = content.split(END, 1)[1]
    new_content = before + new_block + after
    if new_content == content:
        print("activity already up to date")
        return 0
    with open(README, "w", encoding="utf-8") as f:
        f.write(new_content)
    print(f"updated activity: {len(items)} items")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
