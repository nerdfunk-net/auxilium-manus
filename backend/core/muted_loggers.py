"""Third-party loggers that are held at WARNING by default.

One list for the process start (``core/logging_config.py``) and the Settings / Logging page
(``models/logging_settings.py``). Two reasons to mute a logger:

* **Noise** that drowns application logs (grpc and hpack chatter, watchfiles, netmiko / paramiko
  per-command tracing).
* **Content.** The Hatchet SDK forwards every log record of a task to the task's log in the Hatchet
  dashboard (a second store, ``doc/OPEN_TODOS.md`` "Hatchet task log"). At ``LOG_LEVEL=DEBUG`` the
  Anthropic SDK logs the whole request (the prompt) and netmiko logs every channel read (command
  output, configuration text); ``httpx`` logs the full URL of every request. These stay out of the
  logs unless an administrator sets the logger to a lower level on the Logging page.
"""

from __future__ import annotations

DEFAULT_MUTED_LOGGERS: dict[str, str] = {
    "watchfiles": "WARNING",
    "watchfiles.main": "WARNING",
    "netmiko": "WARNING",
    "paramiko": "WARNING",
    "paramiko.transport": "WARNING",
    "grpc": "WARNING",
    "grpc._cython.cygrpc": "WARNING",
    "hpack": "WARNING",
    "anthropic": "WARNING",
    "httpx": "WARNING",
    "httpx2": "WARNING",
}
