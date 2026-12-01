"""In-app AI assistant API (doc/ai_integration/AI_ASSISTANT.md).

``GET /ai/status`` is open to any signed-in user so the UI can decide whether to render
assistant surfaces. Everything else requires ``ai_assistant:use``. The enable switch is
enforced here on the server for chat; hiding the UI is only a convenience. The one deliberate
exception is ``POST /ai/settings/test``, which works while the assistant is off so a user can
verify a key before switching it on (it is still permission-gated and rate limited).
"""

from __future__ import annotations

# Importing a module registers its routes on ``router``; the order is the order the routes had in
# the single module (status, settings, proxy, test, chat, result downloads, confirms).
# isort: off
from routers.ai_assistant import settings_routes  # noqa: F401  (registers routes)
from routers.ai_assistant import chat  # noqa: F401  (registers routes)
from routers.ai_assistant import results  # noqa: F401  (registers routes)
from routers.ai_assistant import exec_routes  # noqa: F401  (registers routes)

# isort: on
from routers.ai_assistant.api import router

__all__ = ["router"]
