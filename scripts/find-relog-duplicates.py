#!/usr/bin/env python3
"""Report re-logged time-log entries. PRINTS ONLY — never writes.

A re-log is the same work counted twice: the hook re-read a still-open session's
transcript on a later day, re-stamped the marker's date to that run day, and
appended it again. The clock window and the summary come from the marker text,
so they are identical across copies; only the date differs.

Discriminator (matches the observed failure mode):
    identical start time + identical end time + identical summary
    + more than one distinct date  ->  re-logs; the EARLIEST date is the real one.

Grouping spans the WHOLE file, never a single month: a session opened in July
re-logs into August, so a month-scoped pass would miss the crossing groups
entirely and under-report the damage.

Usage:
    python3 scripts/find-relog-duplicates.py <log> [<log> ...]
    python3 scripts/find-relog-duplicates.py --removals-only <log>   # bare lines

Exit status is 0 whether or not duplicates are found; this is a report, not a gate.
"""

import argparse
import re
import sys

ENTRY_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})\s"
    r"(?P<start>\d{2}:\d{2})Z–(?P<end>\d{2}:\d{2})Z\s\|\s"
    r"(?P<category>[a-z][a-z-]*)\s·\s(?P<scope>[a-z][a-z-]*)\s\|\s"
    r"(?P<summary>(?:(?! \| ).)+?)\s\|\s"
    r"(?P<duration>\d+h\s\d+m|\d+h|\d+m)$"
)

DURATION_RE = re.compile(r"^(?:(\d+)h)?(?:\s*(\d+)m)?$")


def parse_duration(text):
    """Minutes represented by 'Nh Nm' | 'Nh' | 'Nm'; 0 if unparseable."""
    m = DURATION_RE.match(text.strip())
    if not m:
        return 0
    hours = int(m.group(1) or 0)
    minutes = int(m.group(2) or 0)
    return hours * 60 + minutes


def read_entries(path):
    """Parsed canonical entries as (lineno, raw, fields). Tolerates legacy cp1252."""
    for encoding in ("utf-8", "cp1252"):
        try:
            with open(path, encoding=encoding) as f:
                lines = f.readlines()
            break
        except UnicodeDecodeError:
            continue
        except OSError as exc:
            print("cannot read %s: %s" % (path, exc), file=sys.stderr)
            return []
    else:
        print("cannot decode %s" % path, file=sys.stderr)
        return []

    out = []
    for lineno, line in enumerate(lines, 1):
        stripped = " ".join(line.split())
        m = ENTRY_RE.match(stripped)
        if m:
            out.append((lineno, stripped, m.groupdict()))
    return out


def group_relogs(entries):
    """Group by (start, end, summary); keep only groups spanning >1 date.

    Category, scope and duration are NOT part of the key — the operator's
    discriminator is clock window plus summary. Where a group disagrees on those
    fields the group is flagged rather than silently merged, so an ambiguous case
    is a human decision instead of a quiet deletion.
    """
    groups = {}
    for lineno, raw, f in entries:
        key = (f["start"], f["end"], f["summary"])
        groups.setdefault(key, []).append((lineno, raw, f))

    relogs = []
    for key, rows in groups.items():
        if len({r[2]["date"] for r in rows}) < 2:
            continue
        rows.sort(key=lambda r: (r[2]["date"], r[0]))
        ambiguous = (
            len({(r[2]["category"], r[2]["scope"], r[2]["duration"]) for r in rows}) > 1
        )
        relogs.append((key, rows, ambiguous))
    relogs.sort(key=lambda g: g[1][0][2]["date"])
    return relogs


def report(path, removals_only):
    entries = read_entries(path)
    relogs = group_relogs(entries)

    if removals_only:
        for _key, rows, _amb in relogs:
            for lineno, raw, _f in rows[1:]:
                print(raw)
        return

    total_minutes = sum(parse_duration(f["duration"]) for _l, _r, f in entries)
    removed_rows = [r for _k, rows, _a in relogs for r in rows[1:]]
    removed_minutes = sum(parse_duration(r[2]["duration"]) for r in removed_rows)
    ambiguous_groups = [g for g in relogs if g[2]]

    print("=" * 78)
    print("FILE: %s" % path)
    print("=" * 78)
    print(
        "parsed %d entries, %.2f h total"
        % (len(entries), total_minutes / 60.0)
    )

    if not relogs:
        print("no re-logged groups found — nothing would be removed")
        print()
        return

    for key, rows, ambiguous in relogs:
        start, end, summary = key
        span = "%s..%s" % (rows[0][2]["date"], rows[-1][2]["date"])
        print()
        print("GROUP  %sZ–%sZ  %s  [%d copies, %s]%s" % (
            start, end, summary, len(rows), span,
            "  ** AMBIGUOUS: category/scope/duration differ **" if ambiguous else "",
        ))
        print("   KEEP   L%-6d %s" % (rows[0][0], rows[0][1]))
        for lineno, raw, _f in rows[1:]:
            print("   REMOVE L%-6d %s" % (lineno, raw))

    print()
    print("-" * 78)
    print("groups with re-logs      : %d" % len(relogs))
    print("lines that WOULD be removed: %d" % len(removed_rows))
    print(
        "hours that WOULD be removed: %.2f h  (of %.2f h logged -> %.2f h true)"
        % (
            removed_minutes / 60.0,
            total_minutes / 60.0,
            (total_minutes - removed_minutes) / 60.0,
        )
    )
    if ambiguous_groups:
        print(
            "AMBIGUOUS groups needing a human call: %d — category/scope/duration "
            "disagree inside the group" % len(ambiguous_groups)
        )
    print("NOTHING WAS WRITTEN. This script only reports.")
    print()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("logs", nargs="+", help="path(s) to .time-log.md")
    ap.add_argument(
        "--removals-only",
        action="store_true",
        help="print only the raw lines that would be removed (for diffing)",
    )
    args = ap.parse_args()
    for path in args.logs:
        report(path, args.removals_only)


if __name__ == "__main__":
    main()
