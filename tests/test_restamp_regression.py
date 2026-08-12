"""Regression: one emitted marker must produce exactly one logged entry, no
matter how many days the session stays alive.

The hook re-reads the WHOLE transcript on every Stop/PreCompact fire, so a marker
emitted on day D is re-observed on every later fire. `correct_entry_date` then
rewrites its date to the RUN day once D is no longer today-or-yesterday, and the
dedup key includes the date — so the re-stamped line looks new and is appended
again. Each extra fire fabricates a billable line for work that happened once.
"""

import datetime
import io
import json
import types

import pytest

from timelog import claude_hook, core


class _FrozenNow(datetime.datetime):
    """datetime.datetime with a pinned now(); everything else inherited."""

    frozen = None

    @classmethod
    def now(cls, tz=None):
        return cls.frozen


def _freeze(monkeypatch, day):
    """Pin the hook's notion of "now" to midday on `day` (UTC)."""
    _FrozenNow.frozen = datetime.datetime.combine(
        day, datetime.time(12, 0), tzinfo=datetime.timezone.utc
    )
    monkeypatch.setattr(
        claude_hook,
        "datetime",
        types.SimpleNamespace(
            datetime=_FrozenNow,
            timezone=datetime.timezone,
            timedelta=datetime.timedelta,
            date=datetime.date,
        ),
    )


def _transcript_with_marker(path, marker_date):
    """One assistant turn: a real marker plus enough tool_use to count as work."""
    text = (
        f"finished the work <time-log>{marker_date.isoformat()} "
        "09:00Z–09:20Z | feature · workspace | implement login flow | 20m</time-log>"
    )
    content = [{"type": "text", "text": text}]
    content += [{"type": "tool_use", "name": "Bash"} for _ in range(3)]
    row = {
        "type": "assistant",
        "timestamp": f"{marker_date.isoformat()}T09:00:00.000Z",
        "message": {"content": content},
    }
    path.write_text(json.dumps(row), encoding="utf-8")
    return str(path)


def _fire(monkeypatch, ws, transcript, day):
    """Run one Stop fire with the clock pinned to `day`."""
    _freeze(monkeypatch, day)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.setattr(claude_hook, "ENFORCE", True)
    monkeypatch.setattr(claude_hook, "SYNTHESIZE", True)
    monkeypatch.setattr(claude_hook, "MIN_WORK_THRESHOLD", 1)
    payload = {
        "transcript_path": transcript,
        "cwd": str(ws),
        "hook_event_name": "Stop",
        "stop_hook_active": True,
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    with pytest.raises(SystemExit):
        claude_hook.main()


def _entries(ws):
    """Canonical entry lines currently in the workspace log.

    Filtered with the real validator so the header's format example — which also
    contains ' | ' and ' · ' — is not miscounted as a logged entry.
    """
    text = (ws / ".time-log.md").read_text(encoding="utf-8")
    return [ln.strip() for ln in text.splitlines() if core.is_valid_entry(ln.strip())]


def test_one_marker_logs_once_across_four_days(tmp_path, monkeypatch):
    """A session alive for four days logs its single marker exactly once.

    This is the billing-integrity guarantee: the log must count work, not fires.
    Before the fix the D+2 and D+3 fires each appended a re-stamped copy.
    """
    ws = tmp_path / "ws"
    ws.mkdir()
    day0 = datetime.date(2026, 8, 1)
    transcript = _transcript_with_marker(tmp_path / "t.jsonl", day0)

    for offset in (0, 1, 2, 3):
        _fire(monkeypatch, ws, transcript, day0 + datetime.timedelta(days=offset))

    entries = _entries(ws)
    assert len(entries) == 1, (
        "one marker must yield one entry; got %d fabricated by re-stamping:\n%s"
        % (len(entries), "\n".join(entries))
    )


def test_relogged_entry_keeps_its_original_date(tmp_path, monkeypatch):
    """The one surviving entry carries the day the work happened, not a run day."""
    ws = tmp_path / "ws"
    ws.mkdir()
    day0 = datetime.date(2026, 8, 1)
    transcript = _transcript_with_marker(tmp_path / "t.jsonl", day0)

    for offset in (0, 3):
        _fire(monkeypatch, ws, transcript, day0 + datetime.timedelta(days=offset))

    entries = _entries(ws)
    assert entries == ["2026-08-01 09:00Z–09:20Z | feature · ws-workspace | implement login flow | 20m"]


def test_genuinely_stale_date_is_still_corrected(tmp_path, monkeypatch):
    """A first-seen marker with a wrong date is still rewritten to the run day.

    Guards the fix against over-reach: date-correction must keep working for a
    marker the log has never seen — only a re-observation is left alone.
    """
    ws = tmp_path / "ws"
    ws.mkdir()
    run_day = datetime.date(2026, 8, 10)
    transcript = _transcript_with_marker(tmp_path / "t.jsonl", datetime.date(2026, 7, 1))

    _fire(monkeypatch, ws, transcript, run_day)

    entries = _entries(ws)
    assert len(entries) == 1
    assert entries[0].startswith("2026-08-10 "), entries[0]
