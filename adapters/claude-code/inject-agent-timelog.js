#!/usr/bin/env node
// PreToolUse hook (matcher: Agent) — appends the time-log marker instruction to
// every subagent prompt, so a dispatched agent is told to log its own time
// without the dispatcher having to remember.
//
// Output contract: Claude Code modifies tool input ONLY via
// hookSpecificOutput.updatedInput. An earlier version of this hook echoed the
// whole modified input object back on stdout, which newer Claude Code ignores —
// it exits 0 with valid JSON, so the hook appeared healthy while doing nothing.
// tests/test_inject_agent_timelog.py pins the output shape, and the size at
// which stdout truncation would silently reintroduce the same no-op.
//
// Disable with TIMELOG_INJECT=0.

const INSTRUCTION = `

IMPORTANT: End your final response with a time-log marker in this exact format:
<time-log>YYYY-MM-DD HH:MMZ–HH:MMZ | category · scope | summary | duration</time-log>

Rules:
- Times: UTC with Z suffix; en-dash – (U+2013) between the two times
- Separator: middle-dot · (U+00B7) between category and scope
- Scope: bare word (e.g. workspace, backend, frontend) — hook prepends workspace slug
- Duration: Nm · Nh · Nh Nm (e.g. 5m, 1h, 1h 30m)
- Summary: no " | " inside; use commas or em-dashes
- Q&A and discussion count as work — emit a real marker, not SKIP
- Today's date: use current UTC date

Example of a valid marker:
<time-log>2026-08-19 09:00Z–09:20Z | feature · backend | add retry to the sync job | 20m</time-log>

<!-- agent-timelog:injected -->`;

// Machine marker, appended with the instruction and matched on the way back in.
// An English sentence would false-positive on any prompt that merely DISCUSSES
// the instruction — in a repository about time-log markers, that is a live path,
// and the result is a silently un-injected dispatch.
const SENTINEL = "<!-- agent-timelog:injected -->";

// MEDIUM-2: gate on the tool, not merely on "has a string prompt". The matcher
// in hooks.json is the first line of defence but it lives in another file; a
// hand-written registration with a wider matcher would otherwise reach any tool
// carrying a prompt field.
const AGENT_TOOLS = ["Agent", "Task"];

function main(raw) {
  const off = String(process.env.TIMELOG_INJECT || "").toLowerCase();
  if (["0", "false", "no", "off"].indexOf(off) !== -1) return null;

  const input = JSON.parse(raw);
  if (!input || AGENT_TOOLS.indexOf(input.tool_name) === -1) return null;
  const toolInput = input.tool_input;
  if (!toolInput || typeof toolInput.prompt !== "string") return null;
  if (toolInput.prompt.includes(SENTINEL)) return null;

  // Send ONLY the key we change. updatedInput merges — the docs are explicit
  // that it "replaces keys in the tool input object... only the keys you
  // specify are changed". Echoing every key would clobber a concurrently
  // running hook's edits (each hook sees the ORIGINAL input, last writer wins)
  // and would expose every unrelated key to updatedInput schema revalidation.
  return {
    hookSpecificOutput: {
      hookEventName: "PreToolUse",
      updatedInput: { prompt: toolInput.prompt + INSTRUCTION },
    },
  };
}

let data = "";
process.stdin.on("data", (chunk) => {
  data += chunk;
});
process.stdin.on("end", () => {
  let out = null;
  try {
    out = main(data);
  } catch (e) {
    // Fail open. Emitting nothing means "no modification"; emitting malformed
    // JSON could block the dispatch, and blocking is never worth a reminder.
    out = null;
  }
  // No process.exit(0) here. It severs stdout at the 64KB pipe buffer, so a
  // large prompt would emit truncated JSON — which Claude Code treats as "no
  // decision" and ignores, reproducing the exact silent no-op this file exists
  // to fix. Node exits 0 on its own once stdin ends and stdout drains.
  if (out) process.stdout.write(JSON.stringify(out));
});
