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

Map the captured JSON into the `AgentResponse` schema in [../agent-response-format.md](../agent-response-format.md) before calling `grade_replies`:

1. **Validate status:** Require `run.status == "completed"`. Record any other status as a failed repetition (no reply to grade).
2. **Walk `messages`** (using `messages.data` when wrapped in an object):
   - For `role == "assistant"`:
     - For each item in `tool_calls`, append a `ToolCall` with `sequence` (0-based), `id` (`call_id` or `id`), `name` (`function.name` or `name`), and `input` (JSON-parsed `function.arguments` or `arguments`).
     - If `content` has non-empty text (string or concatenated `text` parts) and the message requested no `tool_calls`, update `text`.
   - For `role == "tool"`:
     - Match `tool_call_id` to the pending `ToolCall` (or create one using `tool_name`), and JSON-decode `content` when it parses into `output`.
     - Determine `(status, error, approval_denied)` when `output` is a JSON object (non-objects keep `status: "unknown"`):
       - `output.status == "blocked"` -> `status: "failed"`, `error: output.error || "blocked"`, and `approval_denied: true` if `String(call.input.command)` appears in `approvals_denied[].command`.
       - `output.error` is truthy -> `status: "failed"`, `error: String(output.error)`.
       - `output.exit_code` is a non-zero integer -> `status: "failed"`, `error: "exited with code <exit_code>"`.
       - `output.results` contains any item with a failed status (`failed`, `error`, `timeout`, `cancelled`, `interrupted`) -> `status: "failed"`, `error: "a delegated task did not complete"`.
       - Otherwise -> `status: "succeeded"`, `error: null`.
     - If `call.name == "delegate_task"` and `output.results` is a list, append one `SubagentCall` per item with `name: "subagent"`, `status` (`completed` -> `"succeeded"`, `failed|error|timeout|cancelled|interrupted` -> `"failed"`, else `"unknown"`), `error` (`item.error || item.exit_reason` when failed), `text: item.summary || ""`, and `tool_calls` from `item.tool_trace` (each with `subagent_path: ["subagent"]`, `status: "failed"` if `step.error` else `"unknown"`).
3. **Final fields:** Set `text` to the last non-tool assistant message text (falling back to `run.output`). Copy `input_tokens`, `output_tokens`, and `cached_input_tokens` (`cache_read_tokens` when `<= input_tokens`) from `run.usage`, and `reasoning_tokens` / `model_calls` (`api_call_count`) from `session` if present.

If working from an Assurance Engine stored run record (`run_id`, `status`, `messages`, `session`, and `approvals_denied` at the top level instead of nested under `run`), apply the same rules using the top-level object as `run`.
