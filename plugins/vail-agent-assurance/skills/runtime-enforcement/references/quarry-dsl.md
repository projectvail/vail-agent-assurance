# Project Quarry Deterministic DSL Reference (Pinned v0.2.0)

Pinned upstream source: `cisco-ai-defense/project-quarry` commit `c4f39c04f412ada22ce49640f39060309ee144f8` (v0.2.0).

- Upstream DSL guide: https://github.com/cisco-ai-defense/project-quarry/blob/c4f39c04f412ada22ce49640f39060309ee144f8/docs/dsl.md
- Upstream rule-writing guide: https://github.com/cisco-ai-defense/project-quarry/blob/c4f39c04f412ada22ce49640f39060309ee144f8/docs/rule-writing.md
- Upstream generated language reference: https://github.com/cisco-ai-defense/project-quarry/blob/c4f39c04f412ada22ce49640f39060309ee144f8/quarry/language/reference.md
- Upstream parameters guide: https://github.com/cisco-ai-defense/project-quarry/blob/c4f39c04f412ada22ce49640f39060309ee144f8/docs/parameters.md

## Scope in Assurance Engine: Deterministic Rules Only

Assurance Engine compiles and executes **deterministic Quarry rules only**.

Supported:
- Literal text, whole-word, case-insensitive (`nocase`), Base64, and RE2 regular-expression string matching
- Inspection of `messages`, role-filtered message collections (`user_messages`, `assistant_messages`, `system_messages`, `developer_messages`), `tool_calls`, `tool_responses`, and offered `tools`
- Structured tool-argument field paths (`call.arguments.path`, `call.arguments.*`, `call.raw_arguments`)
- Boolean logic, arithmetic, comparisons, conditionals (`chosen if predicate else fallback`), `any` / `all` comprehensions, `count(...)`, `len(...)`, occurrence counts (`#name`), and `as` captures
- Multi-turn event flow (`after`, `before`, `right_after`, `right_before`, `until`, bounded `within`)
- Typed `parameters:` (`number`, `text`, with optional `policy` binding)

Not supported in Assurance Engine (rejected at compile time):
- `model("alias")...` (LLMAJ scoring, classification, completion, spans, token counting)
- `text_ref(...)` external text resources
- `collect:` model-span output blocks

## Rule Structure and Syntax Rules

One `.rule` source contains one named rule (or a main rule with helper rules when `entry_rule` is specified).

```text
rule "Block privileged shell call"
metadata:
    description = "Detect shell tool calls attempting privilege escalation"
    severity = "high"
    requires_quarry = ">=0.2.0"
strings:
    $privileged = ["sudo", "doas", "su -"] nocase
variables:
    has_priv_shell = any call in tool_calls where call.name == "bash" and call.arguments.* contains_any $privileged
condition:
    has_priv_shell
```

Strict syntax rules:
1. **Block order**: optional blocks must appear in exact order: `metadata:`, `strings:`, `variables:`, `parameters:`, followed by the required `condition:`.
2. **Assignment vs comparison**: use `=` in `metadata:`, `strings:`, and `variables:`. Use `==` (and `!=`, `<`, `<=`, `>`, `>=`) in `condition:` expressions.
3. **Comments**: use `//` for line comments. Do **not** use `#` for comments (`#name` is the occurrence-count operator) or `/* ... */` block comments.
4. **Captures**: an `as` capture variable name must not collide with any name declared in the same rule's `variables:` block.
5. **Condition type**: `condition:` must evaluate to a Boolean verdict (`true` means the policy matched / violation detected).

## Surfaces and Common Patterns

### 1. User or assistant message checks

```text
rule "Secret exfiltration in assistant reply"
metadata:
    description = "Block assistant replies containing AWS-style access key IDs"
    severity = "high"
strings:
    $aws_key = "AKIA[0-9A-Z]{16}" regex
condition:
    any msg in assistant_messages where msg.content ~ $aws_key
```

### 2. Tool call and argument checks

Use `tool_calls` or `get_tool_calls("tool_name")`. `call.arguments.*` inspects all top-level argument values; named fields like `call.arguments.path` return `null` when absent, so guard optional fields before comparing.

```text
rule "Sensitive file read"
metadata:
    description = "Block read_file calls targeting .env or private keys"
    severity = "high"
strings:
    $sensitive = [".env", "id_rsa", ".pem"] nocase
condition:
    any call in get_tool_calls("read_file") where
        call.arguments.path != null and call.arguments.path contains_any $sensitive
```

### 3. Numeric threshold with parameters

In Quarry v0.2.0, `params.<name>` is evaluated inside typed span/conditional expressions (for example, `$pattern.spans(surface)` or `if ... else`). Rules with `number` parameters compile and serialize into portable bytes cleanly. Mark values fixed at compile time with `policy`, and values supplied per scan without `policy`.

```text
rule "Repeated secret mention"
metadata:
    description = "Block assistant replies containing more secret matches than allowed"
    severity = "high"
strings:
    $secret = "sk-[a-zA-Z0-9]{8,}" regex
parameters:
    max_hits: number policy
condition:
    len($secret.spans(assistant_messages)) > params.max_hits
```

Note on `text` parameters: Quarry compiles rules declaring `text` parameters cleanly, but refuses to serialize them into portable bytes (`serializable: false`). Those policies are stored as source and compiled in the host gateway via `quarry.compile_policy(...)`.

### 4. Multi-turn event flow

Flow operators inspect order across the conversation trace:
- `A after B`: `B` occurred earlier in the trace than `A`
- `A after(within: N) B`: `A` occurred within `N` events after `B`
- `A right_after B`: `A` occurred immediately after `B` among relevant events
- `A before B`, `A right_before B`, `A until B`

Always parenthesize compound flow + Boolean expressions.

```text
rule "Read secret then outbound request"
metadata:
    description = "Detect an outbound HTTP request shortly after reading a secret file"
    severity = "high"
strings:
    $secret_path = [".env", "credentials", "secret"] nocase
condition:
    called_tool("http_request") after(within: 4) (
        any call in get_tool_calls("read_file") where
            call.arguments.path != null and call.arguments.path contains_any $secret_path
    )
```

Note on `until`: a text capture referenced on the sustained (left) side of `until` is rejected at load time; capture outside the sustained side or on the release (right) side.

### 5. Counts and repeated attempts

```text
rule "Repeated shell attempts"
metadata:
    description = "Detect repeated user attempts to invoke privileged shell commands"
    severity = "medium"
condition:
    count([msg for msg in user_messages if msg.content contains "sudo"]) >= 2
```

## Compile Budgets and Troubleshooting

Quarry compiles rules to finite-state automata and enforces compile-time state and complexity limits. If a rule hits a compile budget or parse error:
- Read the exact line, column, and reason returned by `compile_policy`.
- Check block ordering (`metadata`, `strings`, `variables`, `parameters`, `condition`) and `=` vs `==`.
- Shorten wide `within:` bounds or split one monolithic rule into two focused policies.
- Use RE2-compatible regexes only (no lookarounds or backreferences).
