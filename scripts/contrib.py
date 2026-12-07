#!/usr/bin/env python3
"""Render the last year of contribution activity as a monospace block and
splice it into README.md.

Rows are months, columns are day-of-month, bar height is that day's volume.
This deliberately reads as a different view from GitHub's own heatmap on the
profile page (which is keyed by weekday), so the two are not redundant.

Only aggregate daily counts are requested. Repository names, commit messages
and any other identifying payload are never fetched, so no private work can
leak into the public profile through this file.
"""

import json
import os
import sys
import urllib.request
from collections import defaultdict
from datetime import date

API = "https://api.github.com/graphql"

# Counts only — no repository or commit fields anywhere in this query.
QUERY = """
query($owner: String!) {
  user(login: $owner) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            weekday
          }
        }
      }
    }
  }
}
"""

BLOCKS = "▁▂▃▄▅▆▇█"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

START = "<!-- activity:start -->"
END = "<!-- activity:end -->"

SECTION = """### `$ cat .activity`

{start}
```
{body}
```
{end}
"""


def fetch(token, owner):
    req = urllib.request.Request(
        API,
        data=json.dumps({"query": QUERY, "variables": {"owner": owner}}).encode(),
        headers={
            "Authorization": "bearer " + token,
            "Content-Type": "application/json",
            "User-Agent": "profile-activity-renderer",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.load(resp)

    if "errors" in payload:
        raise SystemExit("GraphQL error: " + json.dumps(payload["errors"]))
    user = (payload.get("data") or {}).get("user")
    if not user:
        raise SystemExit("GraphQL returned no user for login %r" % owner)
    return user["contributionsCollection"]["contributionCalendar"]


def flatten(calendar):
    days = []
    for week in calendar["weeks"]:
        for day in week["contributionDays"]:
            y, m, d = (int(part) for part in day["date"].split("-"))
            days.append((date(y, m, d), day["contributionCount"], day["weekday"]))
    days.sort(key=lambda row: row[0])
    return days


def scale_cap(counts):
    """Cap the scale at the 90th percentile of active days.

    A single 40-commit day would otherwise flatten every other day to the
    baseline and destroy the rhythm the chart exists to show.
    """
    active = sorted(c for c in counts if c > 0)
    if not active:
        return 1
    return max(active[int(len(active) * 0.9)] if len(active) > 1 else active[0], 1)


def bar(count, cap):
    if count <= 0:
        return BLOCKS[0]
    span = max(cap - 1, 1)
    level = 1 + round((min(count, cap) - 1) / span * 6)
    return BLOCKS[level]


def longest_streak(days):
    best = current = 0
    for _, count, _ in days:
        current = current + 1 if count > 0 else 0
        best = max(best, current)
    return best


def busiest_weekday(days):
    totals = defaultdict(int)
    for _, count, weekday in days:
        totals[weekday] += count
    if not totals:
        return "-"
    return WEEKDAYS[max(totals, key=totals.get)]


def render(calendar):
    days = flatten(calendar)
    cap = scale_cap([count for _, count, _ in days])

    # Slot each day at its day-of-month index so columns line up as a calendar.
    # Days outside the fetched range stay blank rather than reading as zero.
    months = defaultdict(lambda: [" "] * 31)
    totals = defaultdict(int)
    for day, count, _ in days:
        months[(day.year, day.month)][day.day - 1] = bar(count, cap)
        totals[(day.year, day.month)] += count

    lines = []
    for key in sorted(months):
        year, month = key
        label = "%s %d" % (MONTHS[month - 1], year)
        lines.append("%-8s  %s  %4d" % (label, "".join(months[key]), totals[key]))

    lines.append("")
    lines.append(
        "%d contributions · longest streak %dd · busiest %s"
        % (calendar["totalContributions"], longest_streak(days), busiest_weekday(days))
    )
    return "\n".join(lines)


def splice(readme, body):
    section = SECTION.format(start=START, body=body, end=END)

    if START in readme and END in readme:
        head = readme.split(START)[0]
        tail = readme.split(END, 1)[1]
        return head + START + "\n```\n" + body + "\n```\n" + END + tail

    # First successful run creates the section, so the profile never shows an
    # empty placeholder while the workflow is unconfigured.
    return readme.rstrip("\n") + "\n\n" + section


def main():
    # The workflow's own GITHUB_TOKEN is enough: the calendar is read for a
    # named user rather than the token's viewer, so no personal access token
    # is needed. Private contributions are included as bare counts only while
    # the profile setting "Include private contributions" is on.
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise SystemExit("GITHUB_TOKEN is not set (the workflow passes github.token).")
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "").strip() or "KAZUKI-001"

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "README.md")

    with open(path, encoding="utf-8") as handle:
        readme = handle.read()

    updated = splice(readme, render(fetch(token, owner)))

    if updated == readme:
        print("no change")
        return

    with open(path, "w", encoding="utf-8") as handle:
        handle.write(updated)
    print("README.md updated")


if __name__ == "__main__":
    sys.exit(main())
