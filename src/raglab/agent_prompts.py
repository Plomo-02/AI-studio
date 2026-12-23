"""Template utente, risoluzione variabili e filtro contesto per gli agenti componibili."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

AGENT_CONTEXT_KEYS = (
    "question",
    "previous",
    "data",
    "sources",
    "conversation_memory",
    "review_feedback",
)

AgentContextKey = Literal[
    "question",
    "previous",
    "data",
    "sources",
    "conversation_memory",
    "review_feedback",
]

_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([A-Za-z][A-Za-z0-9_.]*)\s*\}\}")
_KNOWN_CONTEXT_KEY_SET = frozenset(AGENT_CONTEXT_KEYS)


def extract_prompt_variables(template: str) -> list[str]:
    """Extract unique `{{token}}` references in order of appearance."""
    seen: set[str] = set()
    ordered: list[str] = []
    for match in _TEMPLATE_VAR_RE.finditer(template or ""):
        token = match.group(1)
        if token not in seen:
            seen.add(token)
            ordered.append(token)
    return ordered


def _serialize_prompt_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def resolve_prompt_variable(token: str, values: dict[str, Any]) -> tuple[bool, str]:
    """Resolve a top-level context key or nested `data.<field>` dot path."""
    parts = token.split(".")
    root = parts[0]
    if root not in _KNOWN_CONTEXT_KEY_SET:
        return False, ""
    if len(parts) == 1:
        return True, _serialize_prompt_value(values.get(root))
    if root != "data":
        return False, ""
    current: Any = values.get("data")
    for part in parts[1:]:
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return True, ""
    return True, _serialize_prompt_value(current)


def render_user_prompt(template: str, values: dict[str, Any]) -> str:
    """Substitute known `{{token}}` placeholders in `template`, keeping unknown ones intact."""

    def _replace(match: re.Match[str]) -> str:
        token = match.group(1)
        resolved, text = resolve_prompt_variable(token, values)
        return text if resolved else match.group(0)

    return _TEMPLATE_VAR_RE.sub(_replace, template or "").strip()


def build_agent_payload(
    values: dict[str, Any],
    *,
    user_prompt: str = "",
    context_inputs: tuple[AgentContextKey, ...] | list[AgentContextKey] | None = None,
    tools: list[Any],
    observations: list[Any],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the agent JSON payload, honoring `context_inputs` filtering and `user_prompt` rendering."""
    selected = AGENT_CONTEXT_KEYS if context_inputs is None else tuple(context_inputs)
    payload: dict[str, Any] = {}
    if user_prompt.strip():
        payload["user_prompt"] = render_user_prompt(user_prompt, values)
    for key in selected:
        if key in _KNOWN_CONTEXT_KEY_SET:
            payload[key] = values.get(key)
    payload["tools"] = tools
    payload["observations"] = observations
    if extra:
        payload.update(extra)
    return payload
