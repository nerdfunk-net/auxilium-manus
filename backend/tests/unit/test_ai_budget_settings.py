"""The sizes of the Ask the Net read budgets are operator settings (D4, doc/AI_TOOL_CHAIN.md §62).

Each size is an environment variable read by ``core.config.Settings``; the default is the size
the budget had when it was a constant. The ``Budget`` objects take their size at import, so the
wiring is checked in a fresh interpreter.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from core.config import Settings

BACKEND = Path(__file__).resolve().parents[2]

# (variable, Settings attribute, default, expression of the module that must carry it)
BUDGETS = (
    (
        "AI_NAUTOBOT_READ_PER_MINUTE",
        "ai_nautobot_read_per_minute",
        60,
        "services.ai_assistant.nautobot_query_reader:BUDGET.attempts",
    ),
    (
        "REPORTS_QUERY_PER_MINUTE",
        "reports_query_per_minute",
        60,
        "services.ai_assistant.report_reader:BUDGET_ATTEMPTS",
    ),
    (
        "AI_PARSE_PER_MINUTE",
        "ai_parse_per_minute",
        12,
        "services.ai_assistant.tools.output_parse_tools:PARSE_BUDGET.attempts",
    ),
    (
        "AI_LEARN_REPLAY_PER_10_MINUTES",
        "ai_learn_replay_per_10_minutes",
        4,
        "services.ai_assistant.tools.bgp_learn_tools:REPLAY_BUDGET.attempts",
    ),
    (
        "AI_CATALYST_READ_PER_MINUTE",
        "ai_catalyst_read_per_minute",
        20,
        "services.ai_assistant.catalyst_center_reader:BUDGET.attempts",
    ),
    (
        "AI_ACI_READ_PER_MINUTE",
        "ai_aci_read_per_minute",
        20,
        "services.ai_assistant.aci_reader:BUDGET.attempts",
    ),
)
IDS = [variable for variable, *_ in BUDGETS]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable, *_ in BUDGETS:
        monkeypatch.delenv(variable, raising=False)


@pytest.mark.parametrize(("variable", "attribute", "default", "_where"), BUDGETS, ids=IDS)
def test_the_default_is_the_size_the_budget_had_as_a_constant(
    variable, attribute, default, _where
) -> None:
    assert getattr(Settings(), attribute) == default


@pytest.mark.parametrize(("variable", "attribute", "default", "_where"), BUDGETS, ids=IDS)
def test_the_variable_sets_the_size(monkeypatch, variable, attribute, default, _where) -> None:
    monkeypatch.setenv(variable, "7")
    assert getattr(Settings(), attribute) == 7


@pytest.mark.parametrize(("variable", "attribute", "default", "_where"), BUDGETS, ids=IDS)
@pytest.mark.parametrize("bad", ["0", "-3", "many", "1.5", ""])
def test_a_size_that_is_not_a_positive_integer_stops_the_start(
    monkeypatch, variable, attribute, default, _where, bad
) -> None:
    monkeypatch.setenv(variable, bad)
    with pytest.raises(RuntimeError, match=variable):
        Settings()


def test_a_replay_budget_below_one_comparison_stops_the_start(monkeypatch) -> None:
    """A detail comparison costs two replay slots, so one slot would refuse every call."""
    monkeypatch.setenv("AI_LEARN_REPLAY_PER_10_MINUTES", "1")
    with pytest.raises(RuntimeError, match="AI_LEARN_REPLAY_PER_10_MINUTES"):
        Settings()


def _run_fresh(variable: str, value: str, imports: list[str], expression: str, tmp_path: Path):
    """Import ``imports`` in a new interpreter with ``variable=value`` and print ``expression``
    (evaluated with the imported modules bound by their last name)."""
    code = (
        "import sys, importlib; sys.path.insert(0, sys.argv[1]); "
        f"mods = {{n.rsplit('.', 1)[-1]: importlib.import_module(n) for n in {imports!r}}}; "
        f"print(eval({expression!r}, dict(mods)))"
    )
    env = {
        "PATH": "/usr/bin:/bin",
        "ENV": "development",
        "MANUS_ENV_FILE": "/dev/null",
        "DATA_DIRECTORY": str(tmp_path / "data"),
        "LOG_DIRECTORY": str(tmp_path / "logs"),
        variable: value,
    }
    done = subprocess.run(  # noqa: S603 - our own interpreter and a fixed program
        [sys.executable, "-c", code, str(BACKEND)],
        env=env,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-800:]
    return done.stdout.strip().splitlines()[-1]


@pytest.mark.parametrize(("variable", "attribute", "default", "where"), BUDGETS, ids=IDS)
def test_the_budget_takes_its_size_from_the_variable(
    tmp_path, variable, attribute, default, where
) -> None:
    module, expression = where.split(":")
    out = _run_fresh(variable, "9", [module], f"{module.rsplit('.', 1)[-1]}.{expression}", tmp_path)
    assert out == "9"


def test_the_rest_report_query_endpoint_uses_the_same_size(tmp_path) -> None:
    """``reports-query`` is one bucket for REST and the assistant, so the sizes must agree (a
    mismatch makes ``rate_limited`` fail at import); both are read from one variable."""
    out = _run_fresh(
        "REPORTS_QUERY_PER_MINUTE",
        "9",
        ["routers.reports", "services.ai_assistant.report_reader", "core.rate_limit"],
        "rate_limit._BUCKET_BUDGETS['reports-query'], report_reader.BUDGET_ATTEMPTS",
        tmp_path,
    )
    assert out == "((9, 60), 9)"
