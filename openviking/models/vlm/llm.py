# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""VLM JSON response parsing helper delegating to shared CLI LLM utilities."""

from typing import Any, Optional, Union

from openviking_cli.utils.llm import parse_json_from_response as _parse_json_str


def parse_json_from_response(response: Union[str, Any]) -> Optional[Any]:
    """Parse a JSON object from an LLM text string or VLMResponse object."""
    if hasattr(response, "content"):
        response = response.content
    if not isinstance(response, str):
        return None
    return _parse_json_str(response)
