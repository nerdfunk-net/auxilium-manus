"""The one ``APIRouter`` of the assistant routes; each module of this package adds its routes to it.

A single router (not one per module, included into a parent) keeps ``router.routes`` the flat list
of routes that the route tests inspect.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/ai", tags=["ai-assistant"])
