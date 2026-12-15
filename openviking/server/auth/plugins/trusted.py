# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Trusted mode authentication plugin."""

from __future__ import annotations

import hmac
import os
import secrets
import sys
from pathlib import Path
from typing import Optional

from fastapi import Request

from openviking.server.api_keys import APIKeyManager
from openviking.server.auth.plugin import AuthPlugin
from openviking.server.identity import ResolvedIdentity, Role
from openviking_cli.exceptions import (
    InvalidArgumentError,
    PermissionDeniedError,
    UnauthenticatedError,
)

_LOCALHOST_HOSTS = {"127.0.0.1", "localhost", "::1"}
_LOCALHOST_HEADER_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
_LOCAL_TRUST_TOKEN_HEADER = "X-OpenViking-Local-Token"
_LOCAL_TRUST_TOKEN_FILENAME = ".ov_local_token"
_TRUSTED_RELAXED_IDENTITY_PREFIXES = ("/api/v1/admin",)
_TRUSTED_ROLE_HEADER = "X-OpenViking-Role"
_TRUSTED_GROUPS_HEADER = "X-OpenViking-Groups"
_TRUSTED_ASSERTABLE_ROLES = {
    Role.USER: Role.USER,
    Role.ADMIN: Role.ADMIN,
}


def _is_localhost(host: str) -> bool:
    return host in _LOCALHOST_HOSTS


def _extract_host_without_port(raw_host: str) -> str:
    host = raw_host.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        return host[: end + 1] if end != -1 else host
    if ":" in host:
        return host.rsplit(":", 1)[0]
    return host


def mint_local_trust_token(token_dir: Optional[Path] = None) -> tuple[str, Path]:
    """Create a 0600 per-process local trust broker token in data dir."""
    if token_dir is None:
        from openviking.storage.sqlite_base import get_openviking_data_dir

        token_path = get_openviking_data_dir(_LOCAL_TRUST_TOKEN_FILENAME)
    else:
        token_path = Path(token_dir) / _LOCAL_TRUST_TOKEN_FILENAME
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    token_path.write_text(token, encoding="utf-8")
    try:
        os.chmod(token_path, 0o600)
    except OSError:
        pass
    return token, token_path


def verify_local_trust_broker(request: Request) -> bool:
    """Verify loopback-only .ov_local_token while rejecting X-Forwarded-For / Host spoofing."""
    presented = _normalize_request_value(request.headers.get(_LOCAL_TRUST_TOKEN_HEADER))
    if not presented:
        return False

    if request.headers.get("X-Forwarded-For") or request.headers.get("Forwarded"):
        return False

    client_host = getattr(getattr(request, "client", None), "host", None)
    if client_host not in {"127.0.0.1", "::1"}:
        return False

    raw_host = _normalize_request_value(request.headers.get("Host"))
    if raw_host and _extract_host_without_port(raw_host) not in _LOCALHOST_HEADER_HOSTS:
        return False

    expected = getattr(request.app.state, "local_trust_token", None)
    if not expected:
        token_path = getattr(request.app.state, "local_trust_token_path", None)
        if token_path and Path(token_path).is_file():
            try:
                expected = Path(token_path).read_text(encoding="utf-8").strip()
            except OSError:
                expected = None
    if not expected:
        return False
    return hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8"))


def _configured_root_api_key(request: Request) -> Optional[str]:
    config = getattr(request.app.state, "config", None)
    key = getattr(config, "root_api_key", None)
    return key if key != "" else None


def _normalize_request_value(value: object) -> Optional[str]:
    if isinstance(value, str):
        normalized = value.strip()
        return normalized or None
    return None


def _explicit_identity_from_request(request: Request) -> tuple[Optional[str], Optional[str]]:
    path_params = getattr(request, "path_params", {}) or {}
    query_params = request.query_params

    account_id = _normalize_request_value(path_params.get("account_id"))
    if account_id is None:
        account_id = _normalize_request_value(query_params.get("account_id"))

    user_id = _normalize_request_value(path_params.get("user_id"))
    if user_id is None:
        user_id = _normalize_request_value(query_params.get("user_id"))

    return account_id, user_id


def _trusted_request_requires_explicit_identity(path: str) -> bool:
    if path.startswith(_TRUSTED_RELAXED_IDENTITY_PREFIXES):
        return False
    return True


def _group_ids_from_header(request: Request) -> tuple[str, ...]:
    raw_groups = request.headers.get(_TRUSTED_GROUPS_HEADER)
    if raw_groups is None:
        return ()
    group_ids: list[str] = []
    seen: set[str] = set()
    for raw_group_id in raw_groups.split(","):
        group_id = raw_group_id.strip()
        if not group_id:
            continue
        if "/" in group_id or "\\" in group_id:
            raise InvalidArgumentError(f"Invalid group_id: {group_id}")
        if group_id not in seen:
            group_ids.append(group_id)
            seen.add(group_id)
    return tuple(group_ids)


def _asserted_role_from_header(request: Request, *, allow_assertion: bool) -> Optional[Role]:
    raw_role = request.headers.get(_TRUSTED_ROLE_HEADER)
    normalized_role = _normalize_request_value(raw_role)
    if normalized_role is None:
        return None
    if not allow_assertion:
        raise InvalidArgumentError(
            f"{_TRUSTED_ROLE_HEADER} requires trusted mode with Root API Key enabled."
        )

    role = normalized_role.lower()
    if role not in _TRUSTED_ASSERTABLE_ROLES:
        raise InvalidArgumentError(f"{_TRUSTED_ROLE_HEADER} must be one of: user, admin.")
    return _TRUSTED_ASSERTABLE_ROLES[role]


class TrustedAuthPlugin(AuthPlugin):
    """Trusted mode: trust X-OpenViking-Account/User headers.

    Optionally validates a configured root_api_key. Role is looked up from
    APIKeyManager if the user exists, otherwise defaults to USER.
    """

    auth_mode = "trusted"

    async def resolve_identity(
        self,
        request: Request,
        *,
        api_key: Optional[str] = None,
        x_openviking_account: Optional[str] = None,
        x_openviking_user: Optional[str] = None,
    ) -> ResolvedIdentity:
        configured_root_api_key = _configured_root_api_key(request)
        api_key_manager = getattr(request.app.state, "api_key_manager", None)
        resolved_key_identity = None

        is_root = False
        if configured_root_api_key and api_key:
            is_root = hmac.compare_digest(api_key.encode("utf-8"), configured_root_api_key.encode("utf-8"))

        if not is_root and api_key and api_key_manager:
            try:
                resolved_key_identity = api_key_manager.resolve(api_key)
            except Exception:
                resolved_key_identity = None

        local_broker_verified = False
        if not is_root and not api_key and verify_local_trust_broker(request):
            local_broker_verified = True
            is_root = True

        if configured_root_api_key and not local_broker_verified:
            if not api_key:
                raise UnauthenticatedError(
                    "Missing API Key in trusted mode with Root API Key enabled."
                )
            if not is_root and resolved_key_identity is None:
                raise UnauthenticatedError(
                    "Invalid API Key in trusted mode with Root API Key enabled."
                )
        asserted_role = _asserted_role_from_header(
            request,
            allow_assertion=is_root,
        )

        explicit_account_id, explicit_user_id = _explicit_identity_from_request(request)
        if (
            x_openviking_account
            and explicit_account_id
            and x_openviking_account != explicit_account_id
        ):
            raise InvalidArgumentError(
                "Trusted mode X-OpenViking-Account must match explicit account_id in the URL."
            )
        if x_openviking_user and explicit_user_id and x_openviking_user != explicit_user_id:
            raise InvalidArgumentError(
                "Trusted mode X-OpenViking-User must match explicit user_id in the URL."
            )

        effective_account_id = explicit_account_id or x_openviking_account
        effective_user_id = explicit_user_id or x_openviking_user

        if resolved_key_identity is not None:
            if effective_account_id and effective_account_id != resolved_key_identity.account_id:
                raise PermissionDeniedError(
                    "X-OpenViking-Account cannot override account bound to User API Key."
                )
            if effective_user_id and effective_user_id != resolved_key_identity.user_id:
                raise PermissionDeniedError(
                    "X-OpenViking-User cannot override user bound to User API Key."
                )
            effective_account_id = resolved_key_identity.account_id
            effective_user_id = resolved_key_identity.user_id
            if asserted_role is None and resolved_key_identity.role:
                asserted_role = resolved_key_identity.role

        # A verified Root key is the caller identity for admin routes. Path
        # parameters such as ``account_id`` identify the managed resource, so
        # they must not be mistaken for a partial caller identity.
        is_admin_path = request.url.path.startswith(_TRUSTED_RELAXED_IDENTITY_PREFIXES)
        if is_admin_path:
            if is_root:
                return ResolvedIdentity(
                    role=Role.ROOT,
                    account_id=effective_account_id or "trusted",
                    user_id=effective_user_id or "trusted",
                )
            if configured_root_api_key:
                resolved_role = (
                    resolved_key_identity.role
                    if resolved_key_identity is not None and resolved_key_identity.role
                    else Role.USER
                )
                return ResolvedIdentity(
                    role=resolved_role,
                    account_id=effective_account_id or "trusted",
                    user_id=effective_user_id or "trusted",
                    group_ids=_group_ids_from_header(request),
                )
            if bool(effective_account_id) != bool(effective_user_id):
                raise InvalidArgumentError(
                    "Trusted mode requests must include "
                    "X-OpenViking-Account or explicit account_id in the URL and "
                    "X-OpenViking-User or explicit user_id in the URL."
                )
            if not effective_account_id and not effective_user_id:
                return ResolvedIdentity(
                    role=Role.ROOT,
                    account_id="trusted",
                    user_id="trusted",
                )

        if is_root:
            effective_account_id = effective_account_id or "default"
            effective_user_id = effective_user_id or "default"

        if _trusted_request_requires_explicit_identity(request.url.path):
            missing_fields = []
            if not effective_account_id:
                missing_fields.append("X-OpenViking-Account or explicit account_id in the URL")
            if not effective_user_id:
                missing_fields.append("X-OpenViking-User or explicit user_id in the URL")
            if missing_fields:
                raise InvalidArgumentError(
                    "Trusted mode requests must include " + " and ".join(missing_fields) + "."
                )

        api_key_manager = getattr(request.app.state, "api_key_manager", None)
        trusted_role = Role.ROOT if is_root else Role.USER
        if asserted_role is not None:
            trusted_role = asserted_role
        elif not is_root and api_key_manager and effective_account_id and effective_user_id:
            looked_up_role = api_key_manager.get_user_role(effective_account_id, effective_user_id)
            if looked_up_role is not None:
                trusted_role = looked_up_role

        return ResolvedIdentity(
            role=trusted_role,
            account_id=effective_account_id or "trusted",
            user_id=effective_user_id or "trusted",
            group_ids=_group_ids_from_header(request),
        )

    def validate_config(self, config) -> None:
        if config.root_api_key and config.root_api_key != "":
            return
        if _is_localhost(config.host):
            import logging

            logger = logging.getLogger(__name__)
            logger.warning(
                "Trusted mode without API key: authentication trusts "
                "X-OpenViking-Account/User headers. This is allowed because "
                "the server is bound to localhost (%s).",
                config.host,
            )
            return
        import logging

        logger = logging.getLogger(__name__)
        logger.error(
            "SECURITY: server.auth_mode='trusted' requires server.root_api_key when "
            "server.host is '%s' (non-localhost). Only localhost trusted mode may run "
            "without an API key.",
            config.host,
        )
        logger.error(
            "To fix, either:\n"
            "  1. Set server.root_api_key in ov.conf, or\n"
            '  2. Bind trusted mode to localhost (server.host = "127.0.0.1")'
        )
        sys.exit(1)

    async def initialize(self, app, service, config) -> None:
        if config.root_api_key and config.root_api_key != "":
            api_key_manager = APIKeyManager(
                root_key=config.root_api_key,
                viking_fs=service.viking_fs,
                api_key_hashing_enabled=config.api_key_hashing_enabled,
            )
            await api_key_manager.load()
            app.state.api_key_manager = api_key_manager
        else:
            app.state.api_key_manager = None

    def requires_api_key_manager(self) -> bool:
        return False

    def can_skip_api_key_for_bot_proxy(self) -> bool:
        return True

    def get_request_context_checks(
        self,
        path: str,
        identity: ResolvedIdentity,
    ) -> None:
        is_admin_path = path.startswith(_TRUSTED_RELAXED_IDENTITY_PREFIXES)
        if not is_admin_path:
            if not identity.account_id:
                raise InvalidArgumentError(
                    "Trusted mode requests must include X-OpenViking-Account."
                )
            if not identity.user_id:
                raise InvalidArgumentError("Trusted mode requests must include X-OpenViking-User.")
