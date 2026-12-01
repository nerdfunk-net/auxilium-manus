"""Device facts from ``nodeProperties``, cleaned the way pybatfish ``extract_facts`` cleans them.

Batfish knowledge, not shaping for a model: the Ask the Net reader asks ``nodeProperties`` for
only the columns it needs and must report what the slower ``extractFacts`` path would have
reported (AT4-02).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def facts_from_node_properties(
    facts_by_node: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Raw ``nodeProperties`` records as the facts ``extract_facts`` would report for them.

    ``extract_facts`` runs this question too, then drops the ``Interfaces`` column and removes the
    names Batfish constructs itself (strings starting with ``~``) from list values. The same
    cleanup here, so a fact reads the same whichever way it was fetched. Returns new data.
    """
    return {
        node: {
            column: (
                [item for item in value if not (isinstance(item, str) and item.startswith("~"))]
                if isinstance(value, list)
                else value
            )
            for column, value in record.items()
            if column != "Interfaces"
        }
        for node, record in facts_by_node.items()
    }
