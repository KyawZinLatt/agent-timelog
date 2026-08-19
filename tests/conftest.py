"""Suite-wide environment isolation.

The hook reads its knobs from the process environment, so a developer shell that
exports TIMELOG_* leaks straight into the tests. The damaging case is
TIMELOG_DEST=both: `destinations` then includes the operator's real global log,
and the in-process tests both READ it (seeding logged_keys with thousands of live
entries) and WRITE fixtures into it. A fixture written on one run is then
re-observed as already-logged on the next, which suppresses date correction and
fails test_genuinely_stale_date_is_still_corrected — a test failing on state it
created itself, in a file that is billing evidence.

_run_hook in test_claude_hook.py already filters TIMELOG_* for the subprocess it
spawns. This generalises that same rule to every test, including the in-process
ones that call claude_hook.main() directly and so inherit os.environ as-is.

Tests that deliberately exercise a destination still set TIMELOG_DEST and
TIMELOG_GLOBAL_PATH themselves; clearing the ambient value does not stop them.
"""

import os

import pytest


@pytest.fixture(autouse=True)
def _no_inherited_timelog_env(monkeypatch):
    for name in [k for k in os.environ if k.startswith("TIMELOG_")]:
        monkeypatch.delenv(name, raising=False)
