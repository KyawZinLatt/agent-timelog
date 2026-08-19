#!/usr/bin/env node
// PreToolUse hook (matcher: Agent) — appends the time-log marker instruction to
// every subagent prompt, so a dispatched agent is told to log its own time
// without the dispatcher having to remember.
//
// Output contract: Claude Code modifies tool input ONLY via
// hookSpecificOutput.updatedInput. An earlier version of this hook echoed the
// whole modified input object back on stdout, which newer Claude Code ignores —
// it exits 0 with valid JSON, so the hook appeared healthy while doing nothing.
// tests/test_inject_agent_timelog.py pins the output shape for that reason.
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
- Today's date: use current UTC date`;

// A sentinel that survives the surrounding text changing, so a re-dispatched or
// already-annotated prompt is not appended to twice.
const SENTINEL = "End your final response with a time-log marker";

function main(raw) {
  if (process.env.TIMELOG_INJECT === "0") return null;

  const input = JSON.parse(raw);
  const toolInput = input && input.tool_input;
  if (!toolInput || typeof toolInput.prompt !== "string") return null;
  if (toolInput.prompt.includes(SENTINEL)) return null;

  // Send the COMPLETE tool_input, not just the changed key: the contract does
  // not promise a merge, and a partial object would drop sibling fields such as
  // subagent_type.
  return {
    hookSpecificOutput: {
      hookEventName: "PreToolUse",
      updatedInput: Object.assign({}, toolInput, {
        prompt: toolInput.prompt + INSTRUCTION,
      }),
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
  if (out) process.stdout.write(JSON.stringify(out));
  process.exit(0);
});
