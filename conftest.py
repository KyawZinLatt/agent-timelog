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

This file lives at the REPOSITORY ROOT, not in tests/. A tests/-scoped conftest
bounds a process-global hazard by which directory a file happens to sit in, and
a probe placed anywhere else walks straight around it — which is exactly how a
reviewer contaminated the real log while this fixture was active. Rootdir scope
closes that.

Two hazards beyond the TIMELOG_ prefix are handled here as well:

- CLAUDE_PROJECT_DIR redirects the write target just as effectively as
  TIMELOG_DEST, because resolve_workspace prefers it over the payload cwd.
  Clearing one and not the other left the hole half-shut.
- AGENT_TIMELOG_TEST=1 makes the hook itself refuse any destination under
  ~/.claude. Belt and braces on purpose: the env scrub is the primary guard,
  but it is advisory, and this one is enforced by the code that does the writing.
"""

import os

import pytest

# Read at import time, before the hook module's own module-level constants are
# evaluated, so the values below are what those constants see.
os.environ["AGENT_TIMELOG_TEST"] = "1"

# Knobs the hook captures into module constants at import. A fixture cannot
# reach those by deleting env vars — collection imports the module first — so
# they are neutralised here, before import, rather than being claimed as covered.
for _name in (
    "TIMELOG_MIN_TOOLS",
    "TIMELOG_SYNTHESIZE",
    "TIMELOG_ENFORCE",
    "TIMELOG_SKIP_MAX_TOOLS",
    "TIMELOG_REMIND",
    "TIMELOG_REMIND_AFTER",
):
    os.environ.pop(_name, None)


@pytest.fixture(autouse=True)
def _no_inherited_timelog_env(monkeypatch):
    for name in [k for k in os.environ if k.startswith("TIMELOG_")]:
        monkeypatch.delenv(name, raising=False)
    # Not a TIMELOG_ variable, but it redirects the workspace the log is written
    # into, so leaving it set defeats the point of the fixture.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.setenv("AGENT_TIMELOG_TEST", "1")
