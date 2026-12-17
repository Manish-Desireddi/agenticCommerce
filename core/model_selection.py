"""Per-request free-model selection.

A guest's pick travels as an `X-Model-Id` header so one visitor's choice never changes the shared runtime model.
An id that is not free is ignored (the default model serves the request) rather than rejected: a stale pick in
someone's browser must not break every API call.
"""
from __future__ import annotations

from core.free_models import is_free_model_id, canonical_model_id, requested_model

HEADER = b"x-model-id"


class ModelSelectionMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        chosen = None
        for name, value in scope.get("headers", ()):
            if name == HEADER:
                candidate = value.decode("latin-1").strip()
                if is_free_model_id(candidate):
                    chosen = canonical_model_id(candidate)
                break
        token = requested_model.set(chosen)
        try:
            await self.app(scope, receive, send)
        finally:
            requested_model.reset(token)
