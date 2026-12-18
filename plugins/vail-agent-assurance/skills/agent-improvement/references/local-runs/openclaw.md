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

`subagents` and `follow_up` are empty when the run spawned none; `exec_approvals` is empty when none were requested. Keep the parent's `session_key` and each child's session key so denials can be matched to calls in the correct session; a capture with approvals must include every session key. Ambiguous matches are not assigned to a call.

This protocol takes real work to speak, the device signature especially. Before writing a client, ask the user how they run the agent locally: they may already have tooling that records these, and a test that does not check tool calls or subagents may not need them at all (a reply with only `text` is enough for text metrics).

## Normalize

Normalize the captured JSON into VAIL's `AgentResponse` JSON (`text`, `tool_calls`, `subagent_calls`, `structured_output`) before calling `grade_replies`.

Only a final reply with `status: "ok"` and no reported run error has a reply to grade. Failed, timed-out and unfinished runs should be recorded as failed repetitions.

The same mapping applies to the Assurance Engine's stored record of a run, which has the same keys. Older captures without approval records still load, but cannot identify confirmed denials from those records.
