# Deploying a Quarry Policy Alongside an Existing Gateway

Pinned upstream integration guide: https://github.com/cisco-ai-defense/project-quarry/blob/c4f39c04f412ada22ce49640f39060309ee144f8/docs/integration.md

## 1. Install the Matching Quarry Version

Read `quarry_version` from `get_policy` for a saved policy or `compile_policy` for a new rule. The separate `compiler_version` field describes the compiler. The pin below matches this release of Assurance Engine (Quarry 0.2.0). If the versions differ or you cannot establish the original commit, recompile the source and rerun the policy tests with the target gateway version before deployment.

```toml
# pyproject.toml
dependencies = ["cisco-project-quarry"]

[tool.uv.sources]
cisco-project-quarry = { git = "https://github.com/cisco-ai-defense/project-quarry.git", rev = "c4f39c04f412ada22ce49640f39060309ee144f8" }
```

No `[inference]` extra or LLM credentials are needed for deterministic policies.

## 2. Load the Policy at Gateway Startup

Load and prepare the policy once at startup (not per request). Always treat rule sources and compiled policy bytes as trusted, version-controlled deployment artifacts—authenticate or verify checksums of stored compiled bytes before calling `load_compiled_policy`.

### From exported compiled bytes (`.qpol`)

```python
from pathlib import Path
from quarry import load_compiled_policy

compiled_bytes = Path("policies/block_privileged_shell.qpol").read_bytes()
# Verify integrity (for example against a pinned SHA-256 or signed release bundle) before loading.
policy = load_compiled_policy(compiled_bytes)
```

### From `.rule` source (required when the rule declares `text` parameters, or across Quarry upgrades)

```python
from pathlib import Path
from quarry import compile_policy

rule_source = Path("policies/refund_limit.rule").read_text(encoding="utf-8")
policy = compile_policy(
    rule_source,
    policy_parameters={"max_amount": 500},
)
```

## 3. Enforce Fail-Closed at Request, Tool-Call, or Response Boundaries

Normalize the active conversation into OpenAI wire shape (`{"messages": [...], "tools": [...]}`) and evaluate before executing a risky tool call or returning an assistant response. Always call `result.raise_for_status()` so invalid or incomplete scans fail closed instead of looking like a clean pass:

```python
from quarry import ConversationValidationError, IncompleteScanError


def enforce_policy(policy, conversation: dict, scan_params: dict | None = None) -> None:
    try:
        result = policy.scan(conversation, parameters=scan_params, deadline_seconds=1.0)
        result.raise_for_status()
    except (ConversationValidationError, IncompleteScanError) as exc:
        # Fail closed: do not allow the tool call or response through on an incomplete scan.
        # Keep conversation text out of logs and telemetry.
        raise PermissionError("Blocked by runtime policy (incomplete evaluation)") from exc

    if result.rule_matches:
        raise PermissionError(f"Blocked by runtime policy: {result.rule_matches[0]}")
```

In async servers/gateways, use `await policy.scan_async(conversation, parameters=scan_params, deadline_seconds=1.0)`.

Operational hygiene:
- Keep conversation text and tool arguments out of logs, metrics, traces, and client error payloads.
- Recompile saved policies from `.rule` source whenever upgrading `cisco-project-quarry`.
- Choose the enforcement action appropriate to your gateway: hard-block the tool call/turn, convert to human approval, redact, or log in shadow/audit mode during rollout.

## 4. Harness-Specific Integration Patterns

### LangGraph

- **Where to hook**: Wrap tool execution in a custom `ToolNode` wrapper / tool middleware (for pre-tool blocking) or add a post-model guard node between the model node and `ToolNode` / final output.
- **Action on match**: Short-circuit the tool call by returning a synthetic `ToolMessage` refusal (or raising/routing to an approval interrupt) before the real tool runs.

LangChain's `convert_to_openai_messages` can include a top-level `name` on a tool reply. Quarry v0.2.0 rejects that field as invalid input, so even an allowed call can be blocked after the first tool runs. Remove `name` from the converted tool reply and keep `tool_call_id` so Quarry can link it to the assistant's call. Preserve the call's `function.name` and JSON-encoded `function.arguments`.

```python
from langchain_core.messages import convert_to_openai_messages


def quarry_conversation(state):
    messages = convert_to_openai_messages(state["messages"])
    for message in messages:
        if message["role"] == "tool":
            message.pop("name", None)
    return {"messages": messages}
```

Use `enforce_policy(policy, quarry_conversation(state))` before dispatching the pending call or releasing the final reply. Test a permitted sequence that includes a tool reply followed by another call. Check that the scan completes and the second tool runs.

### Hermes

- **Where to hook**: Enforce in the gateway/proxy layer sitting in front of Hermes's API server or inside a pre-tool-execution hook in the agent runtime before side-effecting tools execute.
- **How to build `conversation`**: Project the session's turns and pending tool call into OpenAI-shaped `messages` (ensure `function.arguments` is a JSON string) and optional `tools`.
- **Action on match**: Reject the pending tool call with a policy-denied tool result or abort the run with a structured error.

### OpenClaw

- **Where to hook**: Enforce in a gateway middleware/proxy sitting alongside OpenClaw's gateway or in a custom tool-approval handler before exec/message/subagent calls are approved.
- **How to build `conversation`**: Map session transcript messages and the proposed tool call (`exec`, `message`, `sessions_spawn`, or plugin tools) into OpenAI-shaped `messages`, placing the proposed tool call as the latest `assistant` message's `tool_calls` entry.
- **Action on match**: Deny the exec/tool approval or terminate the turn before the gateway dispatches the tool.
