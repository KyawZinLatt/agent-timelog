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

from timelog import core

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


def test_injected_instruction_carries_a_marker_the_validator_accepts():
    """Pins the PAYLOAD, not just the envelope.

    Every other test here passes against a mutant whose instruction has been
    stripped to the sentinel and a bare <time-log> tag — a subagent would then
    be told to emit a marker with no format at all, every marker it produced
    would fail validation, and nothing would go red. So assert against the
    project's own oracle: the example embedded in the instruction must be an
    entry core.is_valid_entry accepts.
    """
    out = json.loads(_run(_agent_payload()))
    prompt = out["hookSpecificOutput"]["updatedInput"]["prompt"]

    examples = [
        ln.strip()[len("<time-log>"):-len("</time-log>")]
        for ln in prompt.splitlines()
        if ln.strip().startswith("<time-log>") and ln.strip().endswith("</time-log>")
        and "YYYY" not in ln
    ]
    assert examples, "instruction embeds no concrete example marker"
    for ex in examples:
        assert core.is_valid_entry(ex), "example is not a valid entry: %r" % ex


def test_injected_instruction_states_the_two_separator_characters():
    """The en-dash and middle-dot are what make a marker parseable at all."""
    prompt = json.loads(_run(_agent_payload()))["hookSpecificOutput"]["updatedInput"][
        "prompt"
    ]
    assert "\u2013" in prompt, "en-dash rule missing from the instruction"
    assert "\u00b7" in prompt, "middle-dot rule missing from the instruction"


def test_non_agent_tool_carrying_a_prompt_is_left_alone():
    """The typeof guard alone would inject into anything with a prompt field.

    The hooks.json matcher is the first line of defence, but it lives in another
    file; a hand-written registration with a wider matcher must not reach here.
    """
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "ls", "prompt": "not an agent prompt"},
    }
    assert _run(payload) == ""


def test_task_is_treated_as_an_agent_tool():
    payload = _agent_payload()
    payload["tool_name"] = "Task"
    out = json.loads(_run(payload))
    assert "<time-log>" in out["hookSpecificOutput"]["updatedInput"]["prompt"]


def test_a_prompt_discussing_the_instruction_is_still_injected():
    """The de-dup sentinel must be a machine marker, not an English sentence.

    An English sentinel false-positives on any prompt that merely talks about
    the instruction — likely in this repository specifically — and the dispatch
    is then silently not annotated at all.
    """
    talking = (
        "Review whether we should End your final response with a time-log "
        "marker at all, and whether <time-log> is the right tag."
    )
    out = json.loads(_run(_agent_payload(talking)))
    assert out["hookSpecificOutput"]["updatedInput"]["prompt"].startswith(talking)
    assert "agent-timelog:injected" in (
        out["hookSpecificOutput"]["updatedInput"]["prompt"]
    )


def test_kill_switch_accepts_the_usual_falsey_spellings():
    for value in ("0", "false", "FALSE", "no", "off"):
        assert _run(_agent_payload(), {"TIMELOG_INJECT": value}) == "", value
