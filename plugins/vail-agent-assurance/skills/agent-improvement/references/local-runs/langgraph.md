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

Normalize the captured SSE stream into VAIL's `AgentResponse` JSON (`text`, `tool_calls`, `subagent_calls`, `structured_output`) before calling `grade_replies`. If the graph returns a structured response under a state key other than `structured_response`, extract `structured_output` from that key.

A stream that ends with an `error` event is a failed run: record the failure, and there is no reply to grade for that repetition.

The same mapping applies to the Assurance Engine's stored record of a run, `{"events": [{"event": ..., "data": ...}]}`.
