"""A small custom TextFSM template set shared by the custom-template tests."""

from __future__ import annotations

# Overrides ``show version`` for cisco_ios with a different column, and adds a command that
# ntc-templates has no template for.
INDEX = """Template, Hostname, Platform, Command

cisco_ios_show_version.textfsm, .*, cisco_ios, sh[[ow]] ver[[sion]]
cisco_ios_show_widget.textfsm, .*, cisco_ios, show widget
"""

VERSION_TEMPLATE = """Value CUSTOM_HOST (\\S+)

Start
  ^${CUSTOM_HOST}\\s+uptime -> Record
"""

WIDGET_TEMPLATE = """Value WIDGET (\\S+)

Start
  ^widget\\s+${WIDGET} -> Record
"""

FILES = {
    "index": INDEX,
    "cisco_ios_show_version.textfsm": VERSION_TEMPLATE,
    "cisco_ios_show_widget.textfsm": WIDGET_TEMPLATE,
}

SHOW_VERSION = (
    "Cisco IOS Software, Version 15.2(4)M, RELEASE SOFTWARE (fc2)\nrouter1 uptime is 1 day\n"
)
