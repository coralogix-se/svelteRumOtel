"""GenAI span enrichment for Coralogix AI Center dashboards."""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar, Token
from typing import Any

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.sdk.trace import ReadableSpan, Span, SpanProcessor
from strands.hooks import AfterModelCallEvent, HookProvider, HookRegistry

from demo_insights import normalize_finish_reason_for_insights

logger = logging.getLogger("chat-api")

# AI Center resolves users from any of these (see dashboard firstNonNull chain).
GENAI_USER_ATTRIBUTE_KEYS = (
    "gen_ai.request.user",
    "enduser.id",
    "user.id",
)

_request_genai_user: ContextVar[str | None] = ContextVar("request_genai_user", default=None)
_request_conversation_id: ContextVar[str | None] = ContextVar(
    "request_conversation_id", default=None
)
_request_demo_insights: ContextVar[tuple[str, ...]] = ContextVar(
    "request_demo_insights", default=()
)


def stamp_genai_user(span: trace.Span, user_id: str) -> None:
    """Set user identity tags Coralogix AI Center reads for unique users and cost."""
    if not span.is_recording() or not user_id.strip():
        return
    uid = user_id.strip()
    for key in GENAI_USER_ATTRIBUTE_KEYS:
        span.set_attribute(key, uid)


def stamp_genai_conversation(span: trace.Span, conversation_id: str) -> None:
    """Set conversation id used by AI Center longConversations insight."""
    if not span.is_recording() or not conversation_id.strip():
        return
    span.set_attribute("gen_ai.conversation.id", conversation_id.strip())


def set_request_genai_user(user_id: str | None) -> Token[str | None]:
    return _request_genai_user.set(user_id.strip() if user_id else None)


def clear_request_genai_user(token: Token[str | None]) -> None:
    _request_genai_user.reset(token)


def reset_request_genai_user() -> Token[str | None]:
    """Clear user context at the end of an HTTP request."""
    return _request_genai_user.set(None)


def get_request_genai_user() -> str | None:
    return _request_genai_user.get()


def set_request_conversation_id(conversation_id: str | None) -> Token[str | None]:
    return _request_conversation_id.set(
        conversation_id.strip() if conversation_id else None
    )


def clear_request_conversation_id(token: Token[str | None]) -> None:
    _request_conversation_id.reset(token)


def reset_request_conversation_id() -> Token[str | None]:
    return _request_conversation_id.set(None)


def get_request_conversation_id() -> str | None:
    return _request_conversation_id.get()


def set_request_demo_insights(flags: tuple[str, ...] | list[str] | None) -> Token[tuple[str, ...]]:
    return _request_demo_insights.set(tuple(flags or ()))


def clear_request_demo_insights(token: Token[tuple[str, ...]]) -> None:
    _request_demo_insights.reset(token)


def reset_request_demo_insights() -> Token[tuple[str, ...]]:
    return _request_demo_insights.set(())


def get_request_demo_insights() -> tuple[str, ...]:
    return _request_demo_insights.get()


def extract_user_id_from_headers(headers: Any) -> str | None:
    """Read user id from browser / harness headers."""
    for name in (
        "x-cx-user-id",
        "x-user-id",
        "x-coralogix-user-id",
    ):
        value = headers.get(name)
        if value and str(value).strip():
            return str(value).strip()
    return None


def extract_conversation_id_from_headers(headers: Any) -> str | None:
    for name in (
        "x-cx-conversation-id",
        "x-conversation-id",
    ):
        value = headers.get(name)
        if value and str(value).strip():
            return str(value).strip()
    return None


def stamp_finish_reason_on_span(span: trace.Span, stop_reason: str) -> None:
    """Mirror finish_reason onto top-level tags the AI Center tool-call widgets query."""
    if not span.is_recording():
        return
    reason = normalize_finish_reason_for_insights(
        stop_reason, request_flags=get_request_demo_insights()
    )
    if not reason:
        return
    span.set_attribute("gen_ai.completion.0.finish_reason", reason)
    span.set_attribute("gen_ai.response.finish_reasons", reason)


def _coerce_json_object(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def _json_schema_from_tool_def(tool: dict[str, Any]) -> dict[str, Any]:
    """Extract a JSON Schema object AI Center reads via tool.parameters."""
    input_schema = tool.get("inputSchema")
    if isinstance(input_schema, dict):
        nested = input_schema.get("json")
        if isinstance(nested, dict):
            return nested
        if input_schema.get("properties") or input_schema.get("type"):
            return input_schema

    fn = tool.get("function")
    if isinstance(fn, dict):
        params = fn.get("parameters")
        coerced = _coerce_json_object(params)
        if coerced is not None:
            return coerced

    existing = _coerce_json_object(tool.get("parameters"))
    if existing is not None:
        return existing
    return {"type": "object", "properties": {}}


def _parameters_string_from_schema(schema: dict[str, Any]) -> str:
    return json.dumps(schema, separators=(",", ":"))


def _parse_tool_definitions(raw: Any) -> list[dict[str, Any]] | None:
    if isinstance(raw, list):
        return raw if all(isinstance(item, dict) for item in raw) else None
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, list) and all(isinstance(item, dict) for item in parsed):
            return parsed
    return None


def _enrich_tool_definition(tool: dict[str, Any]) -> dict[str, Any]:
    enriched = dict(tool)
    schema = _json_schema_from_tool_def(tool)
    if not enriched.get("parameters"):
        enriched["parameters"] = _parameters_string_from_schema(schema)
    return enriched


def _openai_request_tools(definitions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """OpenAI-style tool list (Ad() in AI Center also reads gen_ai.request.tools)."""
    request_tools: list[dict[str, Any]] = []
    for tool in definitions:
        fn = tool.get("function")
        if isinstance(fn, dict) and fn.get("name"):
            request_tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": fn["name"],
                        "description": fn.get("description") or tool.get("description") or "",
                        "parameters": _json_schema_from_tool_def(tool),
                    },
                }
            )
            continue
        name = tool.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        request_tools.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool.get("description") or "",
                    "parameters": _json_schema_from_tool_def(tool),
                },
            }
        )
    return request_tools


def _enrich_tool_definition_attributes(attributes: dict[str, Any]) -> dict[str, Any]:
    """Add parameters to tool definitions so AI Center's param column populates."""
    definitions = _parse_tool_definitions(attributes.get("gen_ai.tool.definitions"))
    if not definitions:
        return attributes

    enriched_defs = [_enrich_tool_definition(tool) for tool in definitions]
    changed = enriched_defs != definitions or "gen_ai.request.tools" not in attributes
    if not changed:
        return attributes

    out = dict(attributes)
    out["gen_ai.tool.definitions"] = json.dumps(enriched_defs, separators=(",", ":"))
    if "gen_ai.request.tools" not in out:
        out["gen_ai.request.tools"] = json.dumps(
            _openai_request_tools(enriched_defs),
            separators=(",", ":"),
        )
    return out


def _enrich_execute_tool_parameters(attributes: dict[str, Any]) -> dict[str, Any]:
    """Mirror schema onto execute_tool spans when Strands only sets json_schema."""
    if attributes.get("gen_ai.tool.parameters"):
        return attributes
    if attributes.get("gen_ai.operation.name") != "execute_tool":
        return attributes

    for key in ("gen_ai.tool.json_schema", "gen_ai.tool.input_schema"):
        schema = _coerce_json_object(attributes.get(key))
        if schema and schema.get("properties"):
            out = dict(attributes)
            out["gen_ai.tool.parameters"] = _parameters_string_from_schema(schema)
            return out
    return attributes


def _finish_reason_from_output_messages(raw: Any) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        messages = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(messages, list):
        return None
    for message in messages:
        if not isinstance(message, dict):
            continue
        finish = message.get("finish_reason")
        if isinstance(finish, str) and finish.strip():
            return finish.strip()
    return None


def enrich_genai_span_attributes(attributes: dict[str, Any]) -> dict[str, Any]:
    """Export-time helper: add dashboard tags missing from raw Strands spans."""
    updated = attributes
    if "gen_ai.completion.0.finish_reason" not in updated:
        reason = _finish_reason_from_output_messages(
            updated.get("gen_ai.output.messages")
        )
        if reason:
            updated = dict(updated)
            reason = normalize_finish_reason_for_insights(
                reason, request_flags=get_request_demo_insights()
            )
            updated["gen_ai.completion.0.finish_reason"] = reason
            updated.setdefault("gen_ai.response.finish_reasons", reason)
    else:
        # Remap vendor max_tokens → length when truncation demo is enabled (env or request).
        existing = updated.get("gen_ai.completion.0.finish_reason")
        if isinstance(existing, str):
            remapped = normalize_finish_reason_for_insights(
                existing, request_flags=get_request_demo_insights()
            )
            if remapped != existing:
                updated = dict(updated)
                updated["gen_ai.completion.0.finish_reason"] = remapped
                updated["gen_ai.response.finish_reasons"] = remapped

    tool_defs = _enrich_tool_definition_attributes(updated)
    if tool_defs is not updated:
        updated = tool_defs

    execute_params = _enrich_execute_tool_parameters(updated)
    if execute_params is not updated:
        updated = execute_params

    return updated


class GenAiUserSpanProcessor(SpanProcessor):
    """Stamp request user / conversation id onto GenAI spans in the trace."""

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        user_id = get_request_genai_user()
        if user_id:
            stamp_genai_user(span, user_id)
        conversation_id = get_request_conversation_id()
        if conversation_id:
            stamp_genai_conversation(span, conversation_id)

    def on_end(self, span: ReadableSpan) -> None:
        return

    def shutdown(self) -> None:
        return

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


class GenAiDashboardHook(HookProvider):
    """After each model call, expose finish_reason as top-level span attributes."""

    def register_hooks(self, registry: HookRegistry) -> None:
        registry.add_callback(AfterModelCallEvent, self._after_model_call)

    def _after_model_call(self, event: AfterModelCallEvent) -> None:
        if not event.stop_response:
            return
        span = trace.get_current_span()
        stamp_finish_reason_on_span(span, str(event.stop_response.stop_reason))
