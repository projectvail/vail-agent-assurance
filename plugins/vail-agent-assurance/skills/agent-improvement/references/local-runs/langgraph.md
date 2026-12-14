# Capturing a local LangGraph run

`scripts/convert.py --platform langgraph` reads the server-sent events of one run, streamed as the Assurance Engine streams them. Save one file per repetition.

## Run the agent locally

Serve the graph with the LangGraph development server from the agent's directory (the one with `langgraph.json`):

```sh
langgraph dev --port 2024 --no-browser
```

The graph's name in `langgraph.json` is the `assistant_id` below.

## Send one message and capture the stream

Each repetition uses a new thread, so repetitions never see each other's conversation.

```sh
BASE=http://127.0.0.1:2024
THREAD=$(curl -s -X POST "$BASE/threads" -H 'Content-Type: application/json' -d '{}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["thread_id"])')
curl -sN -X POST "$BASE/threads/$THREAD/runs/stream" \
  -H 'Content-Type: application/json' \
  -d @body.json > raw-1.sse
curl -s -X DELETE "$BASE/threads/$THREAD"
```

`body.json` holds the test case's `message`:

```json
{
  "assistant_id": "<graph name>",
  "input": {"messages": [{"role": "user", "content": "<the test case's message>"}]},
  "stream_mode": ["updates"],
  "stream_subgraphs": true
}
```

- `stream_mode` must be `["updates"]` and `stream_subgraphs` true: that is what the converter reads, and what shows tool calls and subagents.
- If the graph's input is not a `messages` list, put the message under the graph's own input key instead.
- Write `body.json` with a JSON library, not by pasting the message into a string by hand, so quotes and newlines in the message stay intact.

## Convert

Run the bundled standard-library script from the `agent-improvement` skill directory:

```sh
python3 scripts/convert.py --platform langgraph raw-1.sse --out reply-1.json
```

If the graph returns a structured response under a state key other than `structured_response`, pass `--structured-output-key <key>`.

A stream that ends with an `error` event is a failed run: `convert.py` reports it, and there is no reply to grade for that repetition.

The converter also accepts the Assurance Engine's stored record of a run, `{"events": [{"event": ..., "data": ...}]}`.
