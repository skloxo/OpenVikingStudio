#!/usr/bin/env python3
"""Export full OpenAPI schema (including internal/conditional routers) for static API contract gating."""

from __future__ import annotations

import contextlib
import io
import json
import logging
import sys

from fastapi.routing import APIRoute


def main() -> int:
    logging.disable(logging.CRITICAL)
    with contextlib.redirect_stdout(io.StringIO()):
        from openviking.server.app import create_app

        app = create_app()
        existing_paths = {getattr(route, "path", None) for route in app.routes}
        try:
            from openviking.server.oauth.router import router as oauth_router

            if "/api/v1/auth/oauth-verify" not in existing_paths:
                app.include_router(oauth_router)
        except Exception:
            pass
        for route in app.routes:
            if isinstance(route, APIRoute) and not route.include_in_schema:
                route.include_in_schema = True
        app.openapi_schema = None
        spec = app.openapi()
    sys.stdout.write(json.dumps(spec))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
