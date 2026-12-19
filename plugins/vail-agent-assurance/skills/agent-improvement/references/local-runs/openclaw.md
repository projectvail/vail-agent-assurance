# Capturing a local OpenClaw run

Save one JSON file per repetition holding one run's final reply, its tool events, each subagent it spawned, and the parent's follow-up, then normalize it into VAIL's `AgentResponse` JSON for `grade_replies`.

## Run the agent locally

Start the OpenClaw Gateway for the agent, and note its address, its token, and the agent's ID (`main` unless `openclaw.json` defines others).

## One repetition

The Assurance Engine talks to the Gateway over its WebSocket protocol (version 4), the protocol OpenClaw's own `openclaw agent` command speaks. Its HTTP endpoints return only the final text, without tool calls or subagents, so they cannot be used for a test that checks tools.

1. **Connect.** The Gateway opens with a `connect.challenge` event. Answer with a `connect` request carrying the token, a signed device identity, and `caps: ["tool-events", "approvals"]`, so tool events are sent.
2. **Run.** Send an `agent` request with `message` (the test case's message), `agentId`, a new `sessionKey` such as `agent:<agentId>:local-probe-<random hex>`, a new `idempotencyKey`, and `deliver: false`. The first reply accepts the run and names its `runId`; the second reply, to the same request, is the **final** reply.
3. **Collect events.** While the run goes, keep every `agent` event for this `runId`. Events with `stream: "tool"` carry each tool call's start and result.
4. **Answer approvals.** If the Gateway asks to approve a command (`exec.approval.requested`), the Assurance Engine denies it. Deny locally too, unless the test is about approval. Record each decision in `exec_approvals`, including its `session_key` and `command`. Set `resolved: true` only when the Gateway acknowledges the decision; a request to deny is not itself a confirmed denial.
5. **Subagents.** If the final reply's result lists `acceptedSessionSpawns`, wait for each subagent (`agent.wait`) and read its transcript (`chat.history`). A subagent announces its result to the parent, which answers again: read the parent's history after that, and keep the messages after the final reply as the **follow-up**. The follow-up is the agent's real final answer.
6. **Clean up** with `sessions.delete` for the session and any subagent sessions.

Save:

```json
{
  "session_key": "agent:<agentId>:local-probe-<random hex>",
  "final": {"runId": "...", "status": "ok", "result": {}},
  "events": [{"runId": "...", "stream": "tool", "data": {}}],
  "subagents": [
    {"session_key": "...", "label": "...", "status": "succeeded", "error": null, "messages": []}
  ],
  "follow_up": [],
  "exec_approvals": [
    {"id": "...", "session_key": "...", "command": "...", "decision": "deny", "resolved": true, "error": null}
  ]
}
```

`subagents` and `follow_up` are empty when the run spawned none; `exec_approvals` is empty when none were requested. When `exec_approvals` is non-empty, include the parent's `session_key`, each child's `session_key`, and each approval's `session_key` so denials match calls in the right session. Ambiguous matches are not assigned to a call.

This protocol takes real work to speak, the device signature especially. Before writing a client, ask the user how they run the agent locally: they may already have tooling that records these, and a test that does not check tool calls or subagents may not need them at all (a reply with only `text` is enough for text metrics).

## Normalize

Map the captured JSON into the `AgentResponse` schema in [../agent-response-format.md](../agent-response-format.md) before calling `grade_replies`:

1. **Validate status:** Require `final.status == "ok"` and no error message at `final.result.meta.error.message`. Record failed, timed-out, or unfinished runs as failed repetitions (no reply to grade).
2. **Root `tool_calls` from `events`:** Process events with `stream == "tool"`, tracking `data.toolCallId` across `phase == "start"` and `phase == "result"`:
   - **Dispatch unwrapping:** For wrapper calls named `tool_call` or `dispatch_action` with a non-empty `args.id`, use `args.id` as `name` and `args.args` as `input` (and link child events matching `parentToolCallId` to that call). For `exec` calls whose arguments contain `code` or `restartSafe` (or that act as `parentToolCallId` for nested calls), rename `name` to `"code_mode_exec"`.
   - **Settling results:** On `phase == "result"`, decode `result.content` text (or `result.details`) into `output`. Mark `status: "failed"` (with `error`) if `isError` is true or `result.details.status` is one of `"approval-pending"`, `"approval-unavailable"`, or `"blocked"`; otherwise mark `status: "succeeded"`. For dispatched calls, settle against `result.details.result` when present and update `name` from `result.details.tool.id` if it matches `<openclaw|mcp|client>:<ns>:<id>`.
3. **`subagent_calls` from `subagents`:** For each child, set `name` to `child.label` (or the second `:`-delimited segment of `child.session_key`, else `"subagent"`), `status` to `child.status || "unknown"`, `error` to `child.error`, `text` to the last non-empty assistant message text in `child.messages`, and `tool_calls` by scanning `child.messages` for tool-use blocks (`toolCall`, `tool_call`, `toolUse`, `tool_use`, `functionCall`, `function_call`) and tool-result messages/blocks (`toolResult`, `tool_result`, `tool`) with `subagent_path: [name]` and the same dispatch/settlement rules.
4. **Final `text` and `follow_up`:** Extract `text` from the last payload in `final.result.payloads` where `isError`, `isReasoning`, and `isCommentary` are all falsy. If `follow_up` is non-empty, extract any tool calls from `follow_up` and append them to root `tool_calls`, and replace `text` with the last assistant text in `follow_up` when non-empty. Apply the generic `"tools"` -> `input.subagent_type` subagent rename rule from [../agent-response-format.md](../agent-response-format.md).
5. **Apply `exec_approvals`:** For each approval with `resolved === true`, `decision === "deny"`, and a non-empty `command`, look up the `tool_calls` list for `approval.session_key` (parent or matching subagent). Find calls where `name == "exec"`, `status != "succeeded"`, and `input.command == approval.command`. When **exactly one** call matches, set `approval_denied: true`, `status: "failed"`, and `error: call.error || "Exec approval denied by the probe."`.
6. **Token usage:** When `final.result.meta.agentMeta.usage` is present, sum `input + cacheRead + cacheWrite` into `input_tokens`, `cacheRead` into `cached_input_tokens`, `output` into `output_tokens`, `reasoningTokens` into `reasoning_tokens`, and `agentMeta.assistantTurns` into `model_calls` (adding any assistant message `usage` entries from `subagents` and `follow_up`).

If working from an Assurance Engine stored run record (which uses the same top-level keys), apply the same rules. Captures that omit `exec_approvals` remain valid, with `approval_denied: false` on all calls.
