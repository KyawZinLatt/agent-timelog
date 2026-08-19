import json
import os
import subprocess

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL_SH = os.path.join(REPO, "install.sh")
RULE_SRC = os.path.join(REPO, "rules", "time-tracking.md")
BEGIN = "<!-- agent-timelog:begin -->"
END = "<!-- agent-timelog:end -->"


def _run_install(claude_dir):
    # install.sh refuses a CLAUDE_CONFIG_DIR that does not resolve to
    # $HOME/.claude, because a profile layout can symlink hooks/, commands/ and
    # settings.json into shared state. A temp dir is the deliberate case the
    # override exists for.
    env = dict(
        os.environ,
        CLAUDE_CONFIG_DIR=str(claude_dir),
        TIMELOG_ALLOW_ANY_CONFIG_DIR="1",
    )
    return subprocess.run(
        ["bash", INSTALL_SH],
        env=env,
        capture_output=True,
        text=True,
    )


def _registered_commands(claude_dir):
    """event -> list of registered command strings, from the written settings."""
    settings = json.load(open(os.path.join(str(claude_dir), "settings.json")))
    out = {}
    for event, blocks in settings.get("hooks", {}).items():
        out[event] = [h.get("command", "") for b in blocks for h in b.get("hooks", [])]
    return out


def _between_markers(text):
    start = text.index(BEGIN) + len(BEGIN)
    end = text.index(END)
    return text[start:end]


def test_first_install_appends_rule_block(tmp_path):
    rule_file = tmp_path / "CLAUDE.md"
    rule_file.write_text("# My rules\n\nSome existing guidance.\n")

    r = _run_install(tmp_path)
    assert r.returncode == 0, r.stderr

    out = rule_file.read_text()
    assert out.count(BEGIN) == 1
    assert out.count(END) == 1
    assert "# My rules" in out
    assert open(RULE_SRC).read() in out


def test_reinstall_refreshes_stale_rule_block(tmp_path):
    rule_file = tmp_path / "CLAUDE.md"
    rule_file.write_text(
        "# My rules\n\n"
        f"{BEGIN}\n"
        "OLD STALE RULE TEXT — must be replaced\n"
        f"{END}\n\n"
        "## Trailing section preserved\n"
    )

    r = _run_install(tmp_path)
    assert r.returncode == 0, r.stderr

    out = rule_file.read_text()
    # exactly one marker pair, no duplication
    assert out.count(BEGIN) == 1
    assert out.count(END) == 1
    # stale text gone, current rule text present
    assert "OLD STALE RULE TEXT" not in out
    assert open(RULE_SRC).read().strip() in _between_markers(out)
    # surrounding content preserved
    assert "# My rules" in out
    assert "## Trailing section preserved" in out


# The two tests above cover step 4 (the CLAUDE.md rule block) only. Everything
# below covers what install.sh actually installs — without it, the installer
# could stop shipping a hook entirely and the suite would still be green.


def test_install_copies_every_hook_script(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# My rules\n")
    r = _run_install(tmp_path)
    assert r.returncode == 0, r.stderr

    hook_dir = tmp_path / "hooks" / "timelog"
    for name in (
        "__init__.py",
        "core.py",
        "claude_hook.py",
        "remind_hook.py",
        "inject-agent-timelog.js",
    ):
        assert (hook_dir / name).is_file(), f"{name} was not installed"
    assert (tmp_path / "commands" / "log.md").is_file()


def test_install_registers_every_hook_event(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# My rules\n")
    r = _run_install(tmp_path)
    assert r.returncode == 0, r.stderr

    reg = _registered_commands(tmp_path)
    assert set(reg) == {
        "Stop",
        "PreCompact",
        "SubagentStop",
        "PostToolUse",
        "PreToolUse",
    }
    assert any("claude_hook.py" in c for c in reg["Stop"])
    assert any("remind_hook.py" in c for c in reg["PostToolUse"])
    assert any("inject-agent-timelog.js" in c for c in reg["PreToolUse"])


def test_reinstall_does_not_double_register(tmp_path):
    """Two installs must leave one registration per event, not two.

    A second registration makes the hook fire twice per event, and every entry
    is written twice into a file used as billing evidence.
    """
    (tmp_path / "CLAUDE.md").write_text("# My rules\n")
    assert _run_install(tmp_path).returncode == 0
    assert _run_install(tmp_path).returncode == 0

    for event, cmds in _registered_commands(tmp_path).items():
        assert len(cmds) == 1, f"{event} registered {len(cmds)} times: {cmds}"


def test_install_refuses_a_config_dir_outside_the_real_one(tmp_path):
    """Without the override the guard must refuse, not silently proceed."""
    (tmp_path / "CLAUDE.md").write_text("# My rules\n")
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(tmp_path))
    env.pop("TIMELOG_ALLOW_ANY_CONFIG_DIR", None)
    r = subprocess.run(
        ["bash", INSTALL_SH], env=env, capture_output=True, text=True
    )
    assert r.returncode != 0
    assert "resolves to" in r.stderr
    assert not (tmp_path / "hooks" / "timelog").exists(), "refused but still wrote"
