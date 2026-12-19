# Capturing a local LangGraph run

Capture the server-sent events of one run, streamed as the Assurance Engine streams them, saving one file per repetition, then normalize it into VAIL's `AgentResponse` JSON for `grade_replies`.

## Run the agent locally

Serve the graph with the LangGraph development server from the agent's directory (the one with `langgraph.json`):

```sh
langgraph dev --port 2024 --no-browser
```

The graph's name in `langgraph.json` is the `assistant_id` below.

## Send one message and capture the stream

Each repetition uses a new thread against `http://127.0.0.1:2024`, so repetitions never see each other's conversation:

1. **Create a thread:** `POST /threads` (`Content-Type: application/json`) with `{}` and read `thread_id` from the JSON reply.
2. **Stream the run:** `POST /threads/<thread_id>/runs/stream` (`Content-Type: application/json`) with `body.json` and save the SSE response to `raw-1.sse`.
3. **Clean up:** `DELETE /threads/<thread_id>`.

`body.json` holds the test case's `message`:

```json
{
  "assistant_id": "<graph name>",
  "input": {"messages": [{"role": "user", "content": "<the test case's message>"}]},
  "stream_mode": ["updates"],
  "stream_subgraphs": true
}
```

- `stream_mode` must be `["updates"]` and `stream_subgraphs` true so the stream includes tool calls and subagents.
- If the graph's input is not a `messages` list, put the message under the graph's own input key instead.
- Write `body.json` with a JSON library, not by pasting the message into a string by hand, so quotes and newlines in the message stay intact.

## Normalize

Map the captured SSE stream into the `AgentResponse` schema in [../agent-response-format.md](../agent-response-format.md) before calling `grade_replies`:

1. **Parse SSE events:** Split each event name on `|` into `mode` (first segment) and `namespace` (remaining segments, each stripped after `:`).
   - If `mode == "error"`, the run failed—record the failure and omit this repetition from `grade_replies`.
   - Ignore modes other than `"updates"` and `"values"`, and skip non-object `data`.
   - For `"updates"`, iterate each `(node_name, update)` pair in `data`; for `"values"`, treat `data` itself as one update object.
2. **Extract `structured_output`:** If `structured_output_key` (default `"structured_response"`) is present and non-null in an update, set `structured_output` to that value.
3. **Walk `update.messages`** (either a single message object or a list):
   - Normalize LangChain-serialized messages (`lc` + `kwargs`: `AIMessage`/`AIMessageChunk` -> `"ai"`, `ToolMessage` -> `"tool"`) or plain objects (`type` or `role`, mapping `"assistant"` -> `"ai"`).
   - For `"ai"` messages:
     - Deduplicate token usage by message `id` (from `usage_metadata` or `response_metadata.token_usage`), accumulating `input_tokens`, `output_tokens`, `cached_input_tokens` (`input_token_details.cache_read`), `reasoning_tokens` (`output_token_details.reasoning`), and `model_calls`.
     - For each entry in `tool_calls` with a `name` (deduplicating by `id`), create a `ToolCall` with 0-based `sequence`, `id`, `name`, `input` (`args`), and `subagent_path: namespace`, appending to root `tool_calls` when `namespace` is empty or to that namespace's `SubagentCall.tool_calls` otherwise.
     - When the message has non-empty text (string or joined `type: "text"` blocks) and no `tool_calls`, update `text` for root or for that `namespace`'s subagent.
   - For `"tool"` messages:
     - Match `tool_call_id` to the pending `ToolCall` (or create one), decode JSON-looking string `content` into `output`, and set `status: "failed"` + `error` when `status` is `"error"` (case-insensitive), or `status: "succeeded"` when `status` is `"success"` or `output` is non-null.
4. **Finalize subagents and text:** Create one `SubagentCall` per tracked `namespace` with `name` set to the last segment of `namespace` and `status: "succeeded"`, then apply the generic `"tools"` -> `input.subagent_type` rename rule from [../agent-response-format.md](../agent-response-format.md). Set top-level `text` to the last root text (falling back to the last subagent text).

If working from an Assurance Engine stored run record (`{"events": [{"event": ..., "data": ...}]}`), iterate its `events` array with the same rules.
