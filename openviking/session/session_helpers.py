# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Pure helper functions extracted from openviking.session.session (Strangler Facade)."""

from __future__ import annotations

import re
from typing import Any, List, Optional

from openviking.message import Message
from openviking.message.part import ToolPart
from openviking.pyagfs.exceptions import AGFSClientError, AGFSHTTPError, AGFSNotFoundError
from openviking.session.memory.constants import AGENT_EVOLUTION_MEMORY_TYPES
from openviking.session.memory_policy import MemoryPolicy
from openviking_cli.exceptions import NotFoundError
from openviking_cli.utils import get_logger

logger = get_logger(__name__)

_AGENT_TRAINING_REQUIRED_MEMORY_TYPES = frozenset({"experiences"})

# Match inline image transports emitted inside coding-agent tool output.
_INLINE_IMAGE_DATA_URL_RE = re.compile(
    r"data:(image/[a-z0-9.+-]+)(?:;[^;,\s\"'\\]+)*;base64,([a-z0-9+/_=-]+)",
    re.IGNORECASE,
)
_B64_JSON_RE = re.compile(
    r"(([\"'])b64_json\2\s*:\s*)([\"'])([a-z0-9+/_=-]+)\3",
    re.IGNORECASE,
)


def _inline_image_placeholder(mime: str, base64_chars: int) -> str:
    return f"[OpenViking inline image omitted: mime={mime}, base64_chars={base64_chars}]"


def _redact_inline_images(text: str) -> str:
    def replace_data_url(match: re.Match[str]) -> str:
        return _inline_image_placeholder(match.group(1), len(match.group(2)))

    def replace_b64_json(match: re.Match[str]) -> str:
        quote = match.group(3)
        placeholder = _inline_image_placeholder("image/*", len(match.group(4)))
        return f"{match.group(1)}{quote}{placeholder}{quote}"

    return _B64_JSON_RE.sub(replace_b64_json, _INLINE_IMAGE_DATA_URL_RE.sub(replace_data_url, text))


def _redact_inline_images_from_tool_outputs(messages: List[Message]) -> List[Message]:
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolPart):
                part.tool_output = _redact_inline_images(part.tool_output or "")
    return messages


def _publish_telemetry_summary_best_effort(snapshot: Any) -> None:
    """Publish a completed session telemetry summary without affecting the task outcome."""
    if snapshot is None:
        return
    try:
        from openviking.metrics.datasources.telemetry_bridge import (
            TelemetryBridgeEventDataSource,
        )

        TelemetryBridgeEventDataSource.record_summary(snapshot.summary)
    except Exception:
        logger.debug("failed to publish session telemetry summary to metrics bridge", exc_info=True)


def _is_storage_not_found(exc: BaseException) -> bool:
    if isinstance(exc, AGFSClientError):
        return isinstance(exc, AGFSNotFoundError) or (
            isinstance(exc, AGFSHTTPError) and exc.status_code == 404
        )
    if isinstance(exc, (FileNotFoundError, NotFoundError)):
        nested = exc.__cause__ or exc.__context__
        return nested is None or _is_storage_not_found(nested)
    return False


def _wm_debug(msg: str) -> None:
    """Log a WM v2 debug message via the standard logger."""
    logger.debug("wm_v2: %s", msg)


def _enabled_memory_types() -> set[str]:
    """Return enabled memory type names registered for extraction."""
    from openviking.session.memory.memory_type_registry import MemoryTypeRegistry

    return set(MemoryTypeRegistry().list_names(include_disabled=False))


def _validate_memory_policy_types(policy: MemoryPolicy) -> None:
    if policy.memory_types is None:
        return
    policy.validate_memory_types(_enabled_memory_types())


def _apply_agent_evolution_setting(
    policy: MemoryPolicy,
    *,
    agent_evolution_enabled: bool,
) -> MemoryPolicy:
    if agent_evolution_enabled:
        return policy
    effective_types = (
        _enabled_memory_types() if policy.memory_types is None else set(policy.memory_types)
    )
    effective_types -= AGENT_EVOLUTION_MEMORY_TYPES
    return MemoryPolicy(
        self_enabled=policy.self_enabled,
        peer_enabled=policy.peer_enabled,
        memory_types=effective_types,
        enable_working_memory=policy.enable_working_memory,
    )


def _effective_memory_types(policy: MemoryPolicy) -> set[str]:
    if policy.memory_types is None:
        return _enabled_memory_types()
    return set(policy.memory_types)


def _agent_memory_skip_reason(
    *,
    agent_evolution_enabled: bool,
    effective_memory_types: set[str],
    user_config_error: Optional[str] = None,
) -> Optional[str]:
    if user_config_error:
        return "invalid_user_config"
    if not agent_evolution_enabled:
        return "agent_evolution_disabled"
    if not _AGENT_TRAINING_REQUIRED_MEMORY_TYPES.issubset(effective_memory_types):
        return "memory_types_filtered"
    return None
