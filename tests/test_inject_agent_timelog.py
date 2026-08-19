"""The Agent-prompt injector, and specifically the SHAPE it returns.

The shape is the whole point of these tests. The previous version of this hook
appended the instruction correctly but returned the modified input object at the
top level, which newer Claude Code ignores. It exited 0 and emitted valid JSON,
so nothing ever surfaced an error — the hook simply stopped having any effect,
and subagents quietly stopped being told to log their time.

A test that only checked "the instruction text is present somewhere in stdout"
would have passed against that broken version. So these assert the exact
contract: hookSpecificOutput.hookEventName == "PreToolUse" and the modified
prompt living under hookSpecificOutput.updatedInput.
"""

import json
import os
import shutil
import subprocess

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "adapters/claude-code/inject-agent-timelog.js")

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node not on PATH"
)


def _run(payload, env_extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("TIMELOG_")}
    env.update(env_extra or {})
    proc = subprocess.run(
        ["node", SCRIPT],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _agent_payload(prompt="go fix the login bug"):
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "Agent",
        "tool_input": {"prompt": prompt, "subagent_type": "general-purpose"},
    }


def test_returns_the_documented_updated_input_shape():
    out = json.loads(_run(_agent_payload()))
    assert set(out) == {"hookSpecificOutput"}, "no stray top-level keys"
    hso = out["hookSpecificOutput"]
    assert hso["hookEventName"] == "PreToolUse"
    assert "updatedInput" in hso, "modification must live under updatedInput"


def test_does_not_return_the_legacy_echoed_input_shape():
    """Pins the regression: a top-level tool_input is silently ignored."""
    out = json.loads(_run(_agent_payload()))
    assert "tool_input" not in out
    assert "tool_name" not in out


def test_instruction_is_appended_to_the_prompt():
    out = json.loads(_run(_agent_payload()))
    prompt = out["hookSpecificOutput"]["updatedInput"]["prompt"]
    assert prompt.startswith("go fix the login bug")
    assert "<time-log>" in prompt


def test_updated_input_carries_only_the_changed_key():
    """updatedInput MERGES, so echoing every key is wrong, not merely redundant.

    Each parallel PreToolUse hook sees the ORIGINAL input and last writer wins,
    so echoing untouched keys would silently revert a concurrent hook's edit.
    It also exposes unrelated keys to updatedInput schema revalidation.
    """
    out = json.loads(_run(_agent_payload()))
    assert set(out["hookSpecificOutput"]["updatedInput"]) == {"prompt"}


def test_large_prompt_is_not_truncated():
    """A prompt past the 64KB pipe buffer must still yield parseable JSON.

    An earlier version called process.exit(0) after writing, which severed
    stdout at 64KB. The output stayed exit-0 and looked healthy while being
    unparseable, so Claude Code discarded it as "no decision" — the same silent
    no-op this file exists to fix. Every other test here passes against that
    build; only size catches it.
    """
    big = "X" * 200_000
    out = json.loads(_run(_agent_payload(big)))
    prompt = out["hookSpecificOutput"]["updatedInput"]["prompt"]
    assert prompt.startswith(big)
    assert "<time-log>" in prompt


def test_second_pass_does_not_append_twice():
    once = json.loads(_run(_agent_payload()))
    prompt = once["hookSpecificOutput"]["updatedInput"]["prompt"]
    assert _run(_agent_payload(prompt)) == "", "already-annotated prompt is left alone"


def test_kill_switch_suppresses_all_output():
    assert _run(_agent_payload(), {"TIMELOG_INJECT": "0"}) == ""


def test_non_agent_shape_without_a_prompt_is_left_alone():
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "ls"},
    }
    assert _run(payload) == ""


def test_malformed_stdin_fails_open_without_blocking():
    proc = subprocess.run(
        ["node", SCRIPT], input="not json at all", text=True, capture_output=True
    )
    assert proc.returncode == 0
    assert proc.stdout == ""
