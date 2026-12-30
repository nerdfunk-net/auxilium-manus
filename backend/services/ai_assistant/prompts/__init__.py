"""System prompts for the in-app assistant. Kept provider-neutral and free of per-model tuning.

One module per topic. Import from this package: the prompt guards read what it exports
(``tests/unit/test_ai_prompts_exports.py``).
"""

from __future__ import annotations

from services.ai_assistant.prompts.datasets import DATASETS_PROMPT
from services.ai_assistant.prompts.devices import (
    CONFIG_BACKUP_LIVE_PROMPT,
    CONFIG_BACKUP_PROMPT,
    DEVICE_COMMANDS_PROMPT,
    LEARN_GENIE_PROMPT,
    LEARN_PROMPT,
    NEIGHBOR_CABLING_PROMPT,
    NEIGHBOR_MODEL_PROMPT,
    NEIGHBOR_PROMPT,
    PROBE_PROMPT,
)
from services.ai_assistant.prompts.editors import (
    BASE_SYSTEM_PROMPT,
    CONNECTION_TEST_PROMPT,
    INVENTORY_PROMPT,
    REPORT_TEMPLATE_PROMPT,
    TEMPLATE_EDITOR_PROMPT,
    WORKFLOW_EDITOR_PROMPT,
)
from services.ai_assistant.prompts.general import (
    GENERAL_PROMPT,
    PLAYBOOK_PROMPT,
    RESULT_HANDLES_PROMPT,
    general_prompt,
)
from services.ai_assistant.prompts.reports import (
    REPORT_SCHEDULES_PROMPT,
    REPORTS_GENERAL_PROMPT,
    REPORTS_NAUTOBOT_PROMPT,
    REPORTS_PROMPT,
    REPORTS_READ_PROMPT,
)
from services.ai_assistant.prompts.runs import (
    RELEASED_WORKFLOWS_PROMPT,
    RUN_ANALYSIS_RULES,
    RUN_EXPLAIN_PROMPT,
    RUN_VIEWER_PROMPT,
    WALK_TOPOLOGY_PROMPT,
    WORKFLOW_SCHEDULES_PROMPT,
)
from services.ai_assistant.prompts.sources import (
    ACI_PROMPT,
    BATFISH_PROMPT,
    CATALYST_PROMPT,
    CLIENT_DATA_PROMPT,
    DEVICE_NAMES_PROMPT,
    DNS_PROMPT,
    FILE_COMPARE_PROMPT,
    NAUTOBOT_PROMPT,
)

__all__ = [
    "ACI_PROMPT",
    "BASE_SYSTEM_PROMPT",
    "BATFISH_PROMPT",
    "DATASETS_PROMPT",
    "REPORT_SCHEDULES_PROMPT",
    "WORKFLOW_SCHEDULES_PROMPT",
    "CATALYST_PROMPT",
    "CLIENT_DATA_PROMPT",
    "CONFIG_BACKUP_LIVE_PROMPT",
    "CONFIG_BACKUP_PROMPT",
    "CONNECTION_TEST_PROMPT",
    "DEVICE_COMMANDS_PROMPT",
    "DEVICE_NAMES_PROMPT",
    "DNS_PROMPT",
    "FILE_COMPARE_PROMPT",
    "GENERAL_PROMPT",
    "INVENTORY_PROMPT",
    "LEARN_GENIE_PROMPT",
    "LEARN_PROMPT",
    "NAUTOBOT_PROMPT",
    "NEIGHBOR_CABLING_PROMPT",
    "NEIGHBOR_MODEL_PROMPT",
    "NEIGHBOR_PROMPT",
    "PLAYBOOK_PROMPT",
    "PROBE_PROMPT",
    "RELEASED_WORKFLOWS_PROMPT",
    "REPORTS_GENERAL_PROMPT",
    "REPORTS_NAUTOBOT_PROMPT",
    "REPORTS_PROMPT",
    "REPORTS_READ_PROMPT",
    "REPORT_TEMPLATE_PROMPT",
    "RESULT_HANDLES_PROMPT",
    "RUN_ANALYSIS_RULES",
    "RUN_EXPLAIN_PROMPT",
    "RUN_VIEWER_PROMPT",
    "TEMPLATE_EDITOR_PROMPT",
    "WALK_TOPOLOGY_PROMPT",
    "WORKFLOW_EDITOR_PROMPT",
    "general_prompt",
]
