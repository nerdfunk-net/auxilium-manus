"""List the workflow steps that no integration test or gallery workflow uses.

A step counts as *run* when its registry id appears as a quoted string in a module
under ``tests/integration`` (a node built with ``node(..., "<id>", ...)``), or when a
gallery workflow that a test names (``"get-backups"``) contains it and the step is not
disabled in the file. It counts as *gallery* when any file in
``contributing-data/workflow-gallery`` uses it (validated by ``test_gallery_validation.py``,
not necessarily executed). The text match is deliberately simple:
it can over-count (an id mentioned in a comment) but never hides a step that has no
mention at all, which is the list this script exists to produce.

    python scripts/check_integration_coverage.py            # table of uncovered steps
    python scripts/check_integration_coverage.py --all      # every step
    python scripts/check_integration_coverage.py --markdown # table for the coverage doc
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parents[1]
REGISTRY = BACKEND / "workflow_steps" / "registry.yaml"
TESTS = BACKEND / "tests" / "integration"
GALLERY = BACKEND.parent / "contributing-data" / "workflow-gallery"


def registry_ids() -> list[str]:
    plugins = yaml.safe_load(REGISTRY.read_text())["plugins"]
    return [p["id"] for p in plugins if p.get("enabled", True)]


def ids_in_tests(ids: list[str]) -> set[str]:
    text = "\n".join(p.read_text() for p in sorted(TESTS.rglob("*.py")))
    return {i for i in ids if re.search(rf"""["']{re.escape(i)}["']""", text)}


def ids_in_gallery(only: set[str] | None = None, *, skip_disabled: bool = False) -> set[str]:
    """Step kinds of the gallery files (all, or only the stems in ``only``)."""
    used: set[str] = set()
    for path in sorted(GALLERY.glob("*.json")):
        if only is not None and path.stem not in only:
            continue
        for node in json.loads(path.read_text()).get("canvas_nodes", []):
            data = node.get("data", {})
            if skip_disabled and data.get("disabled") is True:
                continue
            if isinstance(data.get("kind"), str):
                used.add(data["kind"])
    return used


def gallery_runs_in_tests() -> set[str]:
    """Stems of the gallery files that a test names (``name="get-backups"``)."""
    text = "\n".join(p.read_text() for p in sorted(TESTS.rglob("test_*.py")))
    return {
        p.stem
        for p in GALLERY.glob("*.json")
        if re.search(rf"""["']{re.escape(p.stem)}["']""", text)
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--all", action="store_true", help="list covered steps too")
    parser.add_argument("--markdown", action="store_true", help="print a markdown table")
    args = parser.parse_args(argv)

    ids = registry_ids()
    run = ids_in_tests(ids) | ids_in_gallery(gallery_runs_in_tests(), skip_disabled=True)
    gallery = ids_in_gallery()
    rows = [(i, i in run, i in gallery) for i in ids if args.all or i not in run]

    if args.markdown:
        print("| Step | Run in integration test | In gallery |")
        print("|---|---|---|")
        for step, in_run, in_gallery in rows:
            print(f"| `{step}` | {'yes' if in_run else 'no'} | {'yes' if in_gallery else 'no'} |")
    else:
        for step, in_run, in_gallery in rows:
            print(f"{'run' if in_run else '---'}  {'gallery' if in_gallery else '-------'}  {step}")

    missing = set(ids) - run
    print(
        f"\n{len(ids)} steps: {len(run)} run in an integration test, {len(missing)} not; "
        f"{len(missing & gallery)} of those are only in the gallery.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
