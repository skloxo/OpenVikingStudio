# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Shared Volcengine HTTP header helpers for VLM and embedder clients."""

from __future__ import annotations

from typing import Dict, Optional

VOLCENGINE_CLIENT_REQUEST_ID_HEADER = "X-Client-Request-Id"
VOLCENGINE_CLIENT_REQUEST_ID = "ToB-direct,OpenViking_Service,openviking-service_cn-beijing"


def build_volcengine_headers(extra_headers: Optional[Dict[str, str]]) -> Dict[str, str]:
    """Return a copy of extra_headers with default Volcengine client request ID populated."""
    headers = dict(extra_headers or {})
    if not any(k.lower() == VOLCENGINE_CLIENT_REQUEST_ID_HEADER.lower() for k in headers):
        headers[VOLCENGINE_CLIENT_REQUEST_ID_HEADER] = VOLCENGINE_CLIENT_REQUEST_ID
    return headers
