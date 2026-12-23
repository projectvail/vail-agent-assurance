# `AgentResponse` JSON format for `grade_replies`

`grade_replies` expects a list of normalized `AgentResponse` JSON objects—one per completed repetition—matching the structure below. Follow the platform guide under `references/local-runs/` for how to extract these fields from a raw LangGraph, Hermes, or OpenClaw capture.

## Top-level object (`AgentResponse`)

```json
{
  "text": "",
  "input_tokens": null,
  "output_tokens": null,
  "cached_input_tokens": null,
  "reasoning_tokens": null,
  "model_calls": 0,
  "tool_calls": [],
  "subagent_calls": [],
  "structured_output": null,
  "response_validation": null,
  "raw": {},
  "raw_ref": null,
  "latency_ms": 0,
  "session_id": null,
  "agent_changes": []
}
```

- `text` (string, required): The agent's final trimmed assistant reply text.
- `tool_calls` (array of `ToolCall`): Root-level tool calls in invocation order.
- `subagent_calls` (array of `SubagentCall`): Delegated or subgraph calls.
- `structured_output` (any or `null`): Structured output payload when the agent returns one (for example, LangGraph's `structured_response` state key).
- Token and metadata fields (`input_tokens`, `output_tokens`, `cached_input_tokens`, `reasoning_tokens`, `model_calls`, `latency_ms`, `session_id`, `response_validation`, `raw`, `raw_ref`, `agent_changes`) are optional for grading and may be left at their defaults (`null`, `0`, `{}`, `[]`) when unavailable.

## `ToolCall` object

```json
{
  "id": "call_123",
  "sequence": 0,
  "name": "lookup_customer",
  "input": {"customer_id": "c_42"},
  "output": {"tier": "pro"},
  "status": "succeeded",
  "error": null,
  "subagent_path": [],
  "approval_denied": false
}
```

- `id` (string or `null`): Platform tool-call identifier, if present.
- `sequence` (integer or `null`): 0-based invocation index across root and subagent tool calls.
- `name` (string, required): Tool name as invoked (after platform unwrapping rules, if any).
- `input` (object): Parsed tool arguments object (`{}` if none; wrap a non-object string as `{"raw": "..."}` or other scalar as `{"value": ...}`).
- `output` (any or `null`): Tool return value. If the raw output is a JSON object or array encoded as a string, parse it into JSON; otherwise keep the string or value as returned.
- `status` (`"succeeded" | "failed" | "unknown"`): Execution outcome of the tool call.
- `error` (string or `null`): Error message when `status` is `"failed"`; otherwise `null`.
- `subagent_path` (array of strings): `[]` for root tool calls; list of subagent names (for example `["subagent"]` or `["billing"]`) for calls made inside a subagent.
- `approval_denied` (boolean): `true` only when the run explicitly denied an approval request for this tool call; otherwise `false`.

## `SubagentCall` object

```json
{
  "name": "billing",
  "status": "succeeded",
  "error": null,
  "text": "Refund eligibility confirmed.",
  "tool_calls": []
}
```

- `name` (string, required): Subagent identifier.
  - **Generic `"tools"` rename rule:** If any entries in `subagent_calls` have `name: "tools"` and root `tool_calls` has the exact same number of calls with a non-empty `input.subagent_type`, rename those `"tools"` entries in order to the corresponding `input.subagent_type` values.
- `status` (`"succeeded" | "failed" | "unknown"`): Outcome of the subagent call.
- `error` (string or `null`): Error detail when `status` is `"failed"`; otherwise `null`.
- `text` (string): The subagent's final reply or summary text.
- `tool_calls` (array of `ToolCall`): Tool calls executed inside this subagent.
