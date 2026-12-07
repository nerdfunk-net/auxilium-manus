"""The ``prompts`` package exports every prompt its modules define.

The prompt guards (tool naming, general profiles) read ``vars(prompts)``. A constant that a
module defines but the package does not export would leave those guards without failing them.
"""

from __future__ import annotations

import importlib
import pkgutil

from services.ai_assistant import prompts


def _constants_by_module() -> dict[str, dict[str, str]]:
    """The upper-case string constants of each module of the package."""
    found: dict[str, dict[str, str]] = {}
    for info in pkgutil.iter_modules(prompts.__path__):
        module = importlib.import_module(f"{prompts.__name__}.{info.name}")
        found[info.name] = {
            name: value
            for name, value in vars(module).items()
            if name.isupper() and isinstance(value, str)
        }
    return found


def test_no_name_has_two_values() -> None:
    values: dict[str, set[str]] = {}
    for constants in _constants_by_module().values():
        for name, value in constants.items():
            values.setdefault(name, set()).add(value)

    assert sorted(name for name, found in values.items() if len(found) > 1) == []


def test_every_public_prompt_is_exported() -> None:
    public = {
        name: value
        for constants in _constants_by_module().values()
        for name, value in constants.items()
        if not name.startswith("_")
    }

    assert public
    missing = sorted(name for name in public if getattr(prompts, name, None) != public[name])
    assert missing == []
    assert set(public) <= set(prompts.__all__)


def test_every_private_fragment_is_part_of_a_prompt_of_its_module() -> None:
    """Its own module: another surface's prompt may repeat the same line (the secrets bullet)."""
    orphans = sorted(
        f"{module}.{name}"
        for module, constants in _constants_by_module().items()
        for name, value in constants.items()
        if name.startswith("_")
        and not any(value in text for other, text in constants.items() if not other.startswith("_"))
    )

    assert orphans == []
