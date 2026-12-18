# Capturing a local Hermes run

Save one JSON file per repetition holding one finished run and its session's messages, then normalize it into VAIL's `AgentResponse` JSON for `grade_replies`.

## Run the agent locally

Start the Hermes Agent API server for the agent, and note its address and API key. Requests carry the key as `Authorization: Bearer <key>`. For a named profile, every path below sits under `/p/<profile>`.

## One repetition

Use a new session ID for every repetition, such as `local-probe-<random hex>`, so repetitions never share a conversation or memory.

1. **Start the run.** `POST /v1/runs` with `{"input": "<the test case's message>", "session_id": "<session id>"}`, and headers `X-Hermes-Session-Id` and `X-Hermes-Session-Key` both set to the session ID. The reply holds `run_id`.
2. **Follow the run's events** with `GET /v1/runs/<run_id>/events` (`Accept: text/event-stream`), reading until an event named `run.completed`, `run.failed`, `run.cancelled` or `run.interrupted`. The stream can be read only once.
   - When an event is an `approval.request`, the agent is waiting for a person to approve a command. The Assurance Engine refuses every approval: `POST /v1/runs/<run_id>/approval` with `{"choice": "deny"}`, and record `{"command", "description", "pattern_keys"}` from the event. Refuse them locally too, unless the test is about what happens when a person approves.
3. **Read the finished run**: `GET /v1/runs/<run_id>`. It holds `status`, `output` and `usage`.
4. **Read the session's messages**: `GET /api/sessions/<session id>/messages`. These hold what each tool was given and returned, and what a delegated subagent did; the events do not.
5. **Optionally read the session**: `GET /api/sessions/<session id>`, which counts model calls. It is used only for cost.
6. **Delete the session**: `DELETE /api/sessions/<session id>`.

Save:

```json
{
  "run": {"run_id": "...", "status": "completed", "output": "...", "usage": {}},
  "approvals_denied": [{"command": "...", "description": "...", "pattern_keys": []}],
  "messages": {"data": []},
  "session": {}
}
```

`run` is the reply from step 3, `messages` the reply from step 4 (its `data` list, or the whole reply), and `session` the reply from step 5 or `null`.

## Normalize

Normalize the captured JSON into VAIL's `AgentResponse` JSON (`text`, `tool_calls`, `subagent_calls`, `structured_output`) before calling `grade_replies`. Only a `completed` run has a reply to grade; record any other status as a failed repetition.

The same mapping applies to the Assurance Engine's stored record of a run, which has `run_id`, `status`, `messages`, `session` and `approvals_denied` at the top level.
