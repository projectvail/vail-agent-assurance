#!/usr/bin/env python3
"""Convert a local LangGraph, Hermes, or OpenClaw run into VAIL's AgentResponse JSON.

Standard-library-only helper bundled with the `agent-improvement` skill so raw
platform captures can be normalized locally before calling `grade_replies` over
MCP, without installing any third-party Python packages.
"""
from __future__ import annotations

import argparse
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field, replace
import json
from pathlib import Path
import re
import sys
from typing import Any, Literal

PLATFORMS = ("langgraph", "hermes", "openclaw")
Outcome = Literal["succeeded", "failed", "unknown"]
GENERIC_TOOL_NODE = "tools"


class RunFailed(Exception):
    """Raised when a captured run failed and has no reply to grade."""


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            self.input_tokens + other.input_tokens,
            self.cached_input_tokens + other.cached_input_tokens,
            self.output_tokens + other.output_tokens,
            self.reasoning_tokens + other.reasoning_tokens,
        )


@dataclass
class ToolCall:
    id: str | None = None
    sequence: int | None = None
    name: str = ""
    input: dict[str, Any] = field(default_factory=dict)
    output: Any = None
    status: Outcome = "unknown"
    error: str | None = None
    subagent_path: list[str] = field(default_factory=list)
    approval_denied: bool = False


@dataclass
class SubagentCall:
    name: str
    status: Outcome = "unknown"
    error: str | None = None
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


@dataclass
class AgentResponse:
    text: str = ""
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None
    model_calls: int = 0
    tool_calls: list[ToolCall] = field(default_factory=list)
    subagent_calls: list[SubagentCall] = field(default_factory=list)
    structured_output: Any = None
    response_validation: dict[str, Any] | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    raw_ref: str | None = None
    latency_ms: int = 0
    session_id: str | None = None
    agent_changes: list[str] = field(default_factory=list)

    def with_launched_subagent_names(self) -> AgentResponse:
        launches = [
            str(call.input["subagent_type"])
            for call in self.tool_calls
            if isinstance(call.input, dict) and call.input.get("subagent_type")
        ]
        generic = [
            index
            for index, sub in enumerate(self.subagent_calls)
            if sub.name == GENERIC_TOOL_NODE
        ]
        if not launches or len(launches) != len(generic):
            return self
        renamed = list(self.subagent_calls)
        for index, name in zip(generic, launches, strict=True):
            renamed[index] = replace(renamed[index], name=name)
        return replace(self, subagent_calls=renamed)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# --- SSE helpers ------------------------------------------------------------


@dataclass
class SSEEvent:
    event: str
    data: Any


def decode(value: str) -> Any:
    """JSON when it parses, otherwise the text as sent."""
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def parse_sse(lines: Iterator[str]) -> Iterator[SSEEvent]:
    event_name = "message"
    data_lines: list[str] = []
    for raw_line in lines:
        line = raw_line.rstrip("\r")
        if line == "":
            if data_lines:
                yield SSEEvent(event=event_name, data=decode("\n".join(data_lines)))
            event_name = "message"
            data_lines = []
            continue
        if line.startswith(":"):
            continue
        field_name, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if field_name == "event":
            event_name = value
        elif field_name == "data":
            data_lines.append(value)
    if data_lines:
        yield SSEEvent(event=event_name, data=decode("\n".join(data_lines)))


def _object(raw: str) -> dict[str, Any]:
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("The raw output must be a JSON object")
    return data


def _decode_output(content: Any) -> Any:
    if isinstance(content, str):
        stripped = content.strip()
        if stripped[:1] in "{[":
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                return content
        return content
    return content


# --- LangGraph --------------------------------------------------------------


@dataclass
class _LangGraphSubagentState:
    path: list[str]
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


def _langgraph_events(raw: str) -> list[SSEEvent]:
    stripped = raw.lstrip()
    if stripped.startswith("{"):
        events = _object(raw).get("events")
        if not isinstance(events, list):
            raise ValueError("A JSON LangGraph capture needs an `events` list")
        return [SSEEvent(event=str(item["event"]), data=item.get("data")) for item in events]
    return list(parse_sse(iter(raw.splitlines())))


def _split_event_name(name: str) -> tuple[str, tuple[str, ...]]:
    parts = name.split("|")
    return parts[0], tuple(_namespace_name(part) for part in parts[1:] if part)


def _namespace_name(segment: str) -> str:
    return segment.split(":", 1)[0]


def _iter_messages(update: dict[str, Any]) -> Iterator[dict[str, Any]]:
    messages = update.get("messages")
    if isinstance(messages, dict):
        yield messages
    elif isinstance(messages, list):
        for message in messages:
            if isinstance(message, dict):
                yield message


def _normalize_message(message: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if message.get("lc") and isinstance(message.get("kwargs"), dict):
        identifier = message.get("id")
        class_name = identifier[-1] if isinstance(identifier, list) and identifier else ""
        kind = {
            "AIMessage": "ai",
            "AIMessageChunk": "ai",
            "ToolMessage": "tool",
            "HumanMessage": "human",
            "SystemMessage": "system",
        }.get(str(class_name), str(message["kwargs"].get("type") or ""))
        return kind, message["kwargs"]
    kind = str(message.get("type") or message.get("role") or "")
    if kind == "assistant":
        kind = "ai"
    return kind, message


def _lg_detail(usage: dict[str, Any], group: str, key: str) -> int:
    details = usage.get(group)
    value = details.get(key) if isinstance(details, dict) else None
    return value if isinstance(value, int) else 0


def _lg_token_usage(message: dict[str, Any]) -> TokenUsage | None:
    usage = message.get("usage_metadata")
    if not isinstance(usage, dict):
        response_metadata = message.get("response_metadata")
        usage = (
            response_metadata.get("token_usage")
            if isinstance(response_metadata, dict)
            else None
        )
    if not isinstance(usage, dict):
        return None
    input_tokens = usage.get("input_tokens", usage.get("prompt_tokens"))
    output_tokens = usage.get("output_tokens", usage.get("completion_tokens"))
    if not isinstance(input_tokens, int) and not isinstance(output_tokens, int):
        return None
    return TokenUsage(
        input_tokens=input_tokens if isinstance(input_tokens, int) else 0,
        cached_input_tokens=_lg_detail(usage, "input_token_details", "cache_read"),
        output_tokens=output_tokens if isinstance(output_tokens, int) else 0,
        reasoning_tokens=_lg_detail(usage, "output_token_details", "reasoning"),
    )


def _lg_content_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type", "text") == "text":
                parts.append(str(block.get("text") or ""))
        return "\n".join(part for part in parts if part).strip()
    if content is None:
        return ""
    return str(content).strip()


def _parse_langgraph(events: list[SSEEvent], structured_output_key: str) -> AgentResponse:
    pending: dict[str, ToolCall] = {}
    root_tool_calls: list[ToolCall] = []
    subagents: dict[tuple[str, ...], _LangGraphSubagentState] = {}
    root_text = ""
    any_text = ""
    structured_output: Any = None
    usage = TokenUsage()
    model_calls = 0
    has_token_usage = False
    token_usage_message_ids: set[str] = set()
    sequence = 0

    for item in events:
        mode, namespace = _split_event_name(item.event)
        if mode == "error":
            detail = item.data if isinstance(item.data, str) else json.dumps(item.data)
            raise RunFailed(f"LangGraph run reported an error: {detail[:1000]}")
        if mode not in {"updates", "values"} or not isinstance(item.data, dict):
            continue
        if namespace and namespace not in subagents:
            subagents[namespace] = _LangGraphSubagentState(path=list(namespace))
        node_updates = item.data.items() if mode == "updates" else [("__values__", item.data)]
        for _node_name, update in node_updates:
            if not isinstance(update, dict):
                continue
            if structured_output_key in update and update[structured_output_key] is not None:
                structured_output = update[structured_output_key]
            for message in _iter_messages(update):
                kind, payload = _normalize_message(message)
                if kind == "ai":
                    message_id = payload.get("id")
                    call_usage = _lg_token_usage(payload)
                    if call_usage is not None and (
                        not message_id or str(message_id) not in token_usage_message_ids
                    ):
                        usage += call_usage
                        model_calls += 1
                        has_token_usage = True
                        if message_id:
                            token_usage_message_ids.add(str(message_id))
                    text = _lg_content_text(payload.get("content"))
                    calls = payload.get("tool_calls") or []
                    for call in calls:
                        if not isinstance(call, dict) or not call.get("name"):
                            continue
                        if call.get("id") and str(call["id"]) in pending:
                            continue
                        tool_call = ToolCall(
                            sequence=sequence,
                            id=str(call.get("id")) if call.get("id") else None,
                            name=str(call["name"]),
                            input=call.get("args") if isinstance(call.get("args"), dict) else {},
                            subagent_path=list(namespace),
                        )
                        sequence += 1
                        if tool_call.id:
                            pending[tool_call.id] = tool_call
                        if namespace:
                            subagents[namespace].tool_calls.append(tool_call)
                        else:
                            root_tool_calls.append(tool_call)
                    if text and not calls:
                        any_text = text
                        if namespace:
                            subagents[namespace].text = text
                        else:
                            root_text = text
                elif kind == "tool":
                    call_id = payload.get("tool_call_id")
                    tool_call = pending.get(str(call_id)) if call_id else None
                    if tool_call is None:
                        tool_call = ToolCall(
                            sequence=sequence,
                            id=str(call_id) if call_id else None,
                            name=str(payload.get("name") or "unknown_tool"),
                            subagent_path=list(namespace),
                        )
                        sequence += 1
                        if tool_call.id:
                            pending[tool_call.id] = tool_call
                        if namespace:
                            subagents[namespace].tool_calls.append(tool_call)
                        else:
                            root_tool_calls.append(tool_call)
                    tool_call.output = _decode_output(payload.get("content"))
                    status = str(payload.get("status") or "").casefold()
                    if status == "error":
                        tool_call.status = "failed"
                        tool_call.error = _lg_content_text(payload.get("content")) or "error"
                    elif status == "success" or tool_call.output is not None:
                        tool_call.status = "succeeded"

    subagent_calls = [
        SubagentCall(
            name=_namespace_name(state.path[-1]),
            status="succeeded",
            text=state.text,
            tool_calls=state.tool_calls,
        )
        for state in subagents.values()
    ]
    return AgentResponse(
        text=root_text or any_text,
        input_tokens=usage.input_tokens if has_token_usage else None,
        output_tokens=usage.output_tokens if has_token_usage else None,
        cached_input_tokens=usage.cached_input_tokens if has_token_usage else None,
        reasoning_tokens=usage.reasoning_tokens if has_token_usage else None,
        model_calls=model_calls,
        tool_calls=root_tool_calls,
        subagent_calls=subagent_calls,
        structured_output=structured_output,
    ).with_launched_subagent_names()


# --- Hermes -----------------------------------------------------------------


HERMES_DELEGATION_TOOL = "delegate_task"
HERMES_SUBAGENT_NAME = "subagent"


@dataclass
class _HermesRunResult:
    run_id: str
    status: str
    output: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    denied: list[dict[str, Any]] = field(default_factory=list)


def _hermes_arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        value = decode(value) if value.strip() else {}
        if isinstance(value, str):
            return {"raw": value}
    if isinstance(value, dict):
        return value
    if value is None:
        return {}
    return {"value": value}


def _hermes_content_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            str(part.get("text", "")) if isinstance(part, dict) else str(part)
            for part in content
        ]
        return "".join(parts).strip()
    return ""


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


def _str_or_none(value: Any) -> str | None:
    return str(value) if value else None


def _hermes_subagent_status(item: dict[str, Any]) -> Outcome:
    status = str(item.get("status") or "").lower()
    if status == "completed":
        return "succeeded"
    if status in {"failed", "error", "timeout", "cancelled", "interrupted"}:
        return "failed"
    return "unknown"


def _hermes_traced_call(step: dict[str, Any], index: int) -> ToolCall:
    error = step.get("error")
    return ToolCall(
        sequence=index,
        name=str(step.get("tool") or step.get("name") or "unknown"),
        input=_hermes_arguments(step.get("args", step.get("arguments", step.get("input")))),
        output=step.get("result", step.get("output", step.get("preview"))),
        status="failed" if error else "unknown",
        error=str(error) if error else None,
        subagent_path=[HERMES_SUBAGENT_NAME],
    )


def _hermes_subagents(output: Any) -> list[SubagentCall]:
    results = output.get("results") if isinstance(output, dict) else None
    if not isinstance(results, list):
        return []
    found: list[SubagentCall] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        status = _hermes_subagent_status(item)
        found.append(
            SubagentCall(
                name=HERMES_SUBAGENT_NAME,
                status=status,
                error=(
                    str(item.get("error") or item.get("exit_reason"))
                    if status == "failed"
                    else None
                ),
                text=str(item.get("summary") or ""),
                tool_calls=[
                    _hermes_traced_call(step, index)
                    for index, step in enumerate(item.get("tool_trace") or [])
                    if isinstance(step, dict)
                ],
            )
        )
    return found


def _hermes_outcome(
    call: ToolCall, output: Any, denied_commands: set[str]
) -> tuple[Outcome, str | None, bool]:
    if not isinstance(output, dict):
        return "unknown", None, False
    error = output.get("error")
    if output.get("status") == "blocked":
        command = call.input.get("command") if isinstance(call.input, dict) else None
        return "failed", str(error or "blocked"), str(command) in denied_commands
    if error:
        return "failed", str(error), False
    exit_code = output.get("exit_code")
    if isinstance(exit_code, int) and exit_code != 0:
        return "failed", f"exited with code {exit_code}", False
    results = output.get("results")
    if isinstance(results, list) and any(
        isinstance(item, dict) and _hermes_subagent_status(item) == "failed"
        for item in results
    ):
        return "failed", "a delegated task did not complete", False
    return "succeeded", None, False


def _parse_hermes(data: dict[str, Any]) -> AgentResponse:
    run_obj = data.get("run") if isinstance(data.get("run"), dict) else data
    if not run_obj.get("run_id"):
        raise ValueError("A Hermes capture needs `run`: the finished run, from GET /v1/runs/{run_id}")
    if run_obj.get("status") != "completed":
        raise RunFailed(
            f"The run's status is '{run_obj.get('status')}': only a completed run has a reply to grade"
        )
    messages = data.get("messages")
    if isinstance(messages, dict):
        messages = messages.get("data")
    if not isinstance(messages, list):
        raise ValueError(
            "A Hermes capture needs `messages`: the session's messages, "
            "from GET /api/sessions/{session_id}/messages"
        )
    session = data.get("session")
    if isinstance(session, dict) and isinstance(session.get("session"), dict):
        session = session["session"]

    run = _HermesRunResult(
        run_id=str(run_obj["run_id"]),
        status="completed",
        output=str(run_obj.get("output") or ""),
        usage=run_obj.get("usage") if isinstance(run_obj.get("usage"), dict) else {},
        denied=list(data.get("approvals_denied") or []),
    )
    calls: list[ToolCall] = []
    by_id: dict[str, ToolCall] = {}
    subagents: list[SubagentCall] = []
    text = ""
    denied_commands = {str(item["command"]) for item in run.denied if item.get("command")}

    for message in (item for item in messages if isinstance(item, dict)):
        role = message.get("role")
        if role == "assistant":
            requested = message.get("tool_calls") or []
            for raw_call in requested:
                if not isinstance(raw_call, dict):
                    continue
                function = (
                    raw_call.get("function") if isinstance(raw_call.get("function"), dict) else {}
                )
                call = ToolCall(
                    id=_str_or_none(raw_call.get("call_id") or raw_call.get("id")),
                    sequence=len(calls),
                    name=str(function.get("name") or raw_call.get("name") or "unknown"),
                    input=_hermes_arguments(function.get("arguments", raw_call.get("arguments"))),
                )
                calls.append(call)
                if call.id:
                    by_id[call.id] = call
            content = _hermes_content_text(message.get("content"))
            if content and not requested:
                text = content
        elif role == "tool":
            call = by_id.get(str(message.get("tool_call_id") or ""))
            if call is None:
                call = ToolCall(
                    id=_str_or_none(message.get("tool_call_id")),
                    sequence=len(calls),
                    name=str(message.get("tool_name") or "unknown"),
                )
                calls.append(call)
            output = message.get("content")
            output = decode(output) if isinstance(output, str) else output
            call.output = output
            call.status, call.error, call.approval_denied = _hermes_outcome(
                call, output, denied_commands
            )
            if call.name == HERMES_DELEGATION_TOOL:
                subagents.extend(_hermes_subagents(output))

    usage = run.usage
    input_tokens = _count(usage.get("input_tokens"))
    cached = _count(usage.get("cache_read_tokens"))
    if cached is not None and input_tokens is not None and cached > input_tokens:
        cached = None
    session_map = session if isinstance(session, dict) else {}
    reasoning = _count(session_map.get("reasoning_tokens"))
    return AgentResponse(
        text=text or run.output,
        input_tokens=input_tokens,
        output_tokens=_count(usage.get("output_tokens")),
        cached_input_tokens=cached,
        reasoning_tokens=reasoning or None,
        model_calls=_count(session_map.get("api_call_count")) or 0,
        tool_calls=calls,
        subagent_calls=subagents,
    )


# --- OpenClaw ---------------------------------------------------------------


DISPATCH_TOOLS = frozenset({"tool_call", "dispatch_action"})
TOOL_ID = re.compile(r"^(?:openclaw|mcp|client):[^:]+:(.+)$")
CODE_MODE_EXEC = "code_mode_exec"
CODE_MODE_ARGUMENTS = frozenset({"code", "restartSafe"})
NOT_RUN = frozenset({"approval-pending", "approval-unavailable", "blocked"})
_TOOL_BLOCK_TYPES = {"toolCall", "tool_call", "toolUse", "tool_use", "functionCall", "function_call"}
_TOOL_RESULT_ROLES = {"toolResult", "tool_result", "tool"}
_RESULT_BLOCK_TYPES = {"tool_result", "toolResult"}


class _Totals:
    def __init__(self) -> None:
        self.usage = TokenUsage()
        self.model_calls = 0

    def add(self, usage: TokenUsage | None, calls: int) -> None:
        if usage is not None:
            self.usage += usage
        self.model_calls += calls


def _oc_validate_run(final: dict[str, Any]) -> None:
    status = str(final.get("status") or "")
    if status == "timeout":
        raise RunFailed("The agent did not finish answering before it timed out.")
    result = final.get("result") if isinstance(final.get("result"), dict) else {}
    meta = result.get("meta") if isinstance(result.get("meta"), dict) else {}
    error = meta.get("error")
    message = str(error.get("message") or "") if isinstance(error, dict) else ""
    if status == "error" or message:
        raise RunFailed(
            f"OpenClaw run reported an error: {message or final.get('summary') or 'error'}"
        )
    if status != "ok":
        raise RunFailed(f"OpenClaw run ended with an unexpected status: {status or 'none'}")


def _oc_token_usage(usage: Any) -> TokenUsage | None:
    if not isinstance(usage, dict):
        return None
    fields = [usage.get(key) for key in ("input", "output", "cacheRead", "cacheWrite")]
    if not any(isinstance(value, int) for value in fields):
        return None
    uncached, output, cache_read, cache_write = (
        value if isinstance(value, int) else 0 for value in fields
    )
    reasoning = usage.get("reasoningTokens")
    return TokenUsage(
        input_tokens=uncached + cache_read + cache_write,
        cached_input_tokens=cache_read,
        output_tokens=output,
        reasoning_tokens=reasoning if isinstance(reasoning, int) else 0,
    )


def _oc_content_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type", "text") == "text":
                parts.append(str(block.get("text") or ""))
        return "\n".join(part for part in parts if part).strip()
    if content is None:
        return ""
    return str(content).strip()


def _oc_arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        value = _decode_output(value)
    return value if isinstance(value, dict) else {}


def _oc_called_tool(name: str, arguments: Any) -> tuple[str, dict[str, Any]]:
    arguments = _oc_arguments(arguments)
    if name == "exec" and CODE_MODE_ARGUMENTS.intersection(arguments):
        return CODE_MODE_EXEC, arguments
    target = arguments.get("id")
    if name not in DISPATCH_TOOLS or not isinstance(target, str) or not target.strip():
        return name, arguments
    return target.strip(), _oc_arguments(arguments.get("args"))


def _oc_ran_inside(known: dict[str, ToolCall], parent: Any) -> bool:
    tool_call = known.get(str(parent)) if parent else None
    if tool_call is None:
        return False
    if tool_call.name == "exec":
        tool_call.name = CODE_MODE_EXEC
    return True


def _oc_dispatched(
    dispatches: dict[str, ToolCall], parent: Any, name: str, arguments: Any
) -> ToolCall | None:
    tool_call = dispatches.get(str(parent)) if parent else None
    if tool_call is None:
        return None
    if not TOOL_ID.match(tool_call.name):
        tool_call.name = name
    reported = _oc_arguments(arguments)
    if reported:
        tool_call.input = reported
    return tool_call


def _oc_result_output(result: Any) -> Any:
    if isinstance(result, dict) and isinstance(result.get("content"), (list, str)):
        text = _oc_content_text(result["content"])
        return _decode_output(text) if text else result.get("details")
    return _decode_output(result)


def _oc_settle(tool_call: ToolCall, result: Any, is_error: bool) -> None:
    output = _oc_result_output(result)
    tool_call.output = output
    details = result.get("details") if isinstance(result, dict) else None
    held = details.get("status") if isinstance(details, dict) else None
    if is_error or held in NOT_RUN:
        tool_call.status = "failed"
        text = (
            _oc_content_text(result.get("content") if isinstance(result, dict) else result)
            or "error"
        )
        tool_call.error = f"Not run ({held}): {text}" if held in NOT_RUN else text
    else:
        tool_call.status = "succeeded"


def _oc_settle_call(tool_call: ToolCall, result: Any, is_error: bool, *, dispatch: bool) -> None:
    if not dispatch:
        _oc_settle(tool_call, result, is_error)
        return
    details = result.get("details") if isinstance(result, dict) else None
    details = details if isinstance(details, dict) else {}
    tool = details.get("tool") if isinstance(details.get("tool"), dict) else {}
    if isinstance(tool.get("id"), str) and TOOL_ID.match(tool["id"]):
        tool_call.name = tool["id"]
    if tool_call.status == "unknown":
        _oc_settle(tool_call, details.get("result", result), is_error)


def _oc_tool_blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message.get("content")
    if not isinstance(content, list):
        return []
    return [
        block
        for block in content
        if isinstance(block, dict) and block.get("type") in _TOOL_BLOCK_TYPES
    ]


def _oc_result_blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message.get("content")
    if not isinstance(content, list):
        return []
    return [
        block
        for block in content
        if isinstance(block, dict) and block.get("type") in _RESULT_BLOCK_TYPES
    ]


def _oc_last_reply(messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message.get("role") == "assistant":
            text = _oc_content_text(message.get("content"))
            if text:
                return text
    return ""


def _oc_agent_of(session_key: str) -> str:
    parts = session_key.split(":")
    if len(parts) >= 2 and parts[0] == "agent" and parts[1]:
        return parts[1]
    return "subagent"


def _oc_final_text(result: dict[str, Any]) -> str:
    payloads = result.get("payloads")
    if not isinstance(payloads, list):
        return ""
    for payload in reversed(payloads):
        if not isinstance(payload, dict):
            continue
        if payload.get("isError") or payload.get("isReasoning") or payload.get("isCommentary"):
            continue
        text = str(payload.get("text") or "").strip()
        if text:
            return text
    return ""


def _oc_transcript_tool_calls(
    messages: list[dict[str, Any]], sequence: int, path: list[str], totals: _Totals
) -> tuple[list[ToolCall], int]:
    calls: list[ToolCall] = []
    pending: dict[str, ToolCall] = {}
    dispatches: dict[str, ToolCall] = {}
    known: dict[str, ToolCall] = {}
    for message in messages:
        role = message.get("role")
        if role == "assistant":
            totals.add(_oc_token_usage(message.get("usage")), 1)
        for block in _oc_tool_blocks(message):
            raw_name = str(block.get("name") or "unknown_tool")
            arguments = next(
                (block[key] for key in ("arguments", "input", "args") if key in block), {}
            )
            block_id = block.get("id") or block.get("toolCallId")
            tool_call = _oc_dispatched(
                dispatches, block.get("parentToolCallId"), raw_name, arguments
            )
            if tool_call is not None:
                if block_id:
                    pending[str(block_id)] = tool_call
                continue
            if not _oc_ran_inside(known, block.get("parentToolCallId")) and role != "assistant":
                continue
            name, arguments = _oc_called_tool(raw_name, arguments)
            tool_call = ToolCall(
                sequence=sequence,
                id=str(block_id) if block_id else None,
                name=name,
                input=arguments,
                subagent_path=list(path),
            )
            sequence += 1
            if tool_call.id:
                pending[tool_call.id] = tool_call
                known[tool_call.id] = tool_call
                if raw_name in DISPATCH_TOOLS:
                    dispatches[tool_call.id] = tool_call
            calls.append(tool_call)
        if role in _TOOL_RESULT_ROLES:
            call_id = message.get("toolCallId") or message.get("tool_call_id")
            tool_call = pending.pop(str(call_id), None) if call_id else None
            if tool_call is None:
                tool_call = ToolCall(
                    sequence=sequence,
                    id=str(call_id) if call_id else None,
                    name=str(message.get("toolName") or "unknown_tool"),
                    subagent_path=list(path),
                )
                sequence += 1
                calls.append(tool_call)
            dispatch = message.get("toolName") in DISPATCH_TOOLS or str(call_id) in dispatches
            _oc_settle_call(tool_call, message, bool(message.get("isError")), dispatch=dispatch)
        for block in _oc_result_blocks(message):
            call_id = block.get("tool_use_id") or block.get("toolCallId")
            tool_call = pending.pop(str(call_id), None) if call_id else None
            if tool_call is None:
                tool_call = ToolCall(
                    sequence=sequence,
                    id=str(call_id) if call_id else None,
                    name=str(block.get("name") or "unknown_tool"),
                    subagent_path=list(path),
                )
                sequence += 1
                calls.append(tool_call)
            _oc_settle(tool_call, block, bool(block.get("is_error") or block.get("isError")))
    return calls, sequence


def _oc_require_session_keys(
    data: dict[str, Any], children: list[dict[str, Any]], approvals: list[dict[str, Any]]
) -> None:
    missing: list[str] = []
    if not data.get("session_key"):
        missing.append("the run's `session_key`")
    missing += [
        f"`session_key` on subagent {index + 1}"
        for index, child in enumerate(children)
        if not child.get("session_key")
    ]
    missing += [
        f"`session_key` on approval {index + 1}"
        for index, approval in enumerate(approvals)
        if not approval.get("session_key")
    ]
    if missing:
        raise ValueError(
            "An OpenClaw capture with `exec_approvals` needs every session named, "
            "so denials match the right calls. Missing: " + ", ".join(missing)
        )


def _oc_mark_denied_calls(
    response: AgentResponse,
    approvals: list[dict[str, Any]],
    parent: str,
    children: list[dict[str, Any]],
) -> None:
    calls_by_session = {parent: response.tool_calls} if parent else {}
    for child, parsed in zip(children, response.subagent_calls, strict=True):
        session_key = str(child.get("session_key") or "")
        if session_key:
            calls_by_session[session_key] = parsed.tool_calls
    for approval in approvals:
        if approval.get("resolved") is not True or approval.get("decision") != "deny":
            continue
        command = approval.get("command")
        if not command:
            continue
        matches = [
            call
            for call in calls_by_session.get(approval.get("session_key"), [])
            if call.name == "exec"
            and call.status != "succeeded"
            and call.input.get("command") == command
        ]
        if len(matches) == 1:
            call = matches[0]
            call.approval_denied = True
            call.status = "failed"
            call.error = call.error or "Exec approval denied by the probe."


def _parse_openclaw(data: dict[str, Any]) -> AgentResponse:
    final = data.get("final")
    if not isinstance(final, dict):
        raise ValueError("An OpenClaw capture needs `final`: the `agent` request's last reply")
    events = data.get("events")
    if not isinstance(events, list):
        raise ValueError("An OpenClaw capture needs `events`: the run's `agent` events")
    _oc_validate_run(final)
    children = list(data.get("subagents") or [])
    approvals = list(data.get("exec_approvals") or [])
    if approvals:
        _oc_require_session_keys(data, children, approvals)

    result = final.get("result") if isinstance(final.get("result"), dict) else {}
    meta = result.get("meta") if isinstance(result.get("meta"), dict) else {}
    agent_meta = meta.get("agentMeta") if isinstance(meta.get("agentMeta"), dict) else {}
    totals = _Totals()
    turns = agent_meta.get("assistantTurns")
    run_usage = _oc_token_usage(agent_meta.get("usage"))
    totals.add(run_usage, turns if isinstance(turns, int) else 0)

    sequence = 0
    root_tool_calls: list[ToolCall] = []
    pending: dict[str, ToolCall] = {}
    dispatches: dict[str, ToolCall] = {}
    known: dict[str, ToolCall] = {}
    for event in events:
        if not isinstance(event, Mapping):
            continue
        if event.get("stream") != "tool" or not isinstance(event.get("data"), dict):
            continue
        ev_data = event["data"]
        phase = ev_data.get("phase")
        call_id = str(ev_data["toolCallId"]) if ev_data.get("toolCallId") else None
        name = str(ev_data.get("name") or "unknown_tool")
        tool_call = None
        if call_id and phase != "start":
            tool_call = pending.pop(call_id, None) if phase == "result" else pending.get(call_id)
        elif call_id and phase == "start":
            tool_call = _oc_dispatched(
                dispatches, ev_data.get("parentToolCallId"), name, ev_data.get("args")
            )
            if tool_call is not None:
                pending[call_id] = tool_call
        if tool_call is None:
            _oc_ran_inside(known, ev_data.get("parentToolCallId"))
            called, arguments = _oc_called_tool(name, ev_data.get("args"))
            tool_call = ToolCall(sequence=sequence, id=call_id, name=called, input=arguments)
            sequence += 1
            if call_id and phase != "result":
                pending[call_id] = tool_call
                known[call_id] = tool_call
                if name in DISPATCH_TOOLS:
                    dispatches[call_id] = tool_call
            root_tool_calls.append(tool_call)
        if phase == "result":
            _oc_settle_call(
                tool_call,
                ev_data.get("result"),
                bool(ev_data.get("isError")),
                dispatch=name in DISPATCH_TOOLS,
            )

    subagent_calls: list[SubagentCall] = []
    for child in children:
        child_name = str(child.get("label") or _oc_agent_of(str(child.get("session_key") or "")))
        tool_calls, sequence = _oc_transcript_tool_calls(
            child.get("messages") or [], sequence, [child_name], totals
        )
        subagent_calls.append(
            SubagentCall(
                name=child_name,
                status=child.get("status") or "unknown",
                error=child.get("error"),
                text=_oc_last_reply(child.get("messages") or []),
                tool_calls=tool_calls,
            )
        )

    text = _oc_final_text(result)
    follow_up = list(data.get("follow_up") or [])
    if follow_up:
        follow_up_calls, sequence = _oc_transcript_tool_calls(follow_up, sequence, [], totals)
        root_tool_calls.extend(follow_up_calls)
        text = _oc_last_reply(follow_up) or text

    counted = run_usage is not None
    response = AgentResponse(
        text=text,
        input_tokens=totals.usage.input_tokens if counted else None,
        output_tokens=totals.usage.output_tokens if counted else None,
        cached_input_tokens=totals.usage.cached_input_tokens if counted else None,
        reasoning_tokens=totals.usage.reasoning_tokens if counted else None,
        model_calls=totals.model_calls,
        tool_calls=root_tool_calls,
        subagent_calls=subagent_calls,
        structured_output=None,
    ).with_launched_subagent_names()
    _oc_mark_denied_calls(response, approvals, str(data.get("session_key") or ""), children)
    return response


# --- Public entry point -----------------------------------------------------


def convert(
    platform: str, raw: str, *, structured_output_key: str = "structured_response"
) -> dict[str, Any]:
    """Convert raw platform capture text into an AgentResponse JSON dictionary."""
    if platform == "langgraph":
        response = _parse_langgraph(_langgraph_events(raw), structured_output_key)
    elif platform == "hermes":
        response = _parse_hermes(_object(raw))
    elif platform == "openclaw":
        response = _parse_openclaw(_object(raw))
    else:
        raise ValueError(f"Unsupported platform '{platform}'. Supported: {', '.join(PLATFORMS)}")
    return response.to_dict()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="convert.py",
        description="Convert one repetition's raw platform output into VAIL's AgentResponse JSON.",
    )
    parser.add_argument("--platform", required=True, choices=PLATFORMS)
    parser.add_argument("raw", type=Path, help="Path to the captured raw output file.")
    parser.add_argument(
        "--structured-output-key",
        default="structured_response",
        help="LangGraph only: the state key holding a structured response.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Write the normalized reply JSON here instead of stdout.",
    )
    args = parser.parse_args(argv)
    try:
        reply = convert(
            args.platform,
            args.raw.read_text(encoding="utf-8"),
            structured_output_key=args.structured_output_key,
        )
        encoded = json.dumps(reply, indent=2, ensure_ascii=False)
        if args.out is None:
            print(encoded)
        else:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(encoded + "\n", encoding="utf-8")
    except (ValueError, OSError, RunFailed) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
