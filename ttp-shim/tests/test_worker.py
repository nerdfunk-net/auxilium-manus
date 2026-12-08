"""Parsing, as it happens inside the one-request process."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from app import runner, worker
from app.worker import FAILED, MATCHED_NOTHING

DATA = "interface Gi1\n description up link\n!\ninterface Gi2\n!\n"
GROUPED = '<group name="interfaces*">\ninterface {{ interface }}\n</group>\n'


async def _parse(template: str, *outputs: str, timeout: float = 20):
    return await runner.run_parse(template, list(outputs), timeout=timeout)


async def test_the_result_is_the_data_without_the_wrapping_lists() -> None:
    [result] = await _parse(GROUPED, DATA)

    assert result == {
        "parsed": {"interfaces": [{"interface": "Gi1"}, {"interface": "Gi2"}]},
        "error": None,
    }


async def test_a_template_without_a_group_gives_a_list_of_matches() -> None:
    [result] = await _parse("interface {{ interface }}\n", DATA)

    assert result["parsed"] == [{"interface": "Gi1"}, {"interface": "Gi2"}]


async def test_each_output_is_parsed_on_its_own() -> None:
    first, second = await _parse(GROUPED, DATA, "nothing here")

    assert first["error"] is None
    assert second == {"parsed": None, "error": MATCHED_NOTHING}


async def test_a_broken_template_is_a_fixed_error() -> None:
    [result] = await _parse("<group name='x'>\n{{ a }}\n", DATA)

    assert result == {"parsed": None, "error": FAILED}


async def test_a_macro_works_and_what_it_prints_does_not_spoil_the_answer() -> None:
    template = (
        "<macro>\ndef up(data):\n    print('noise')\n    import os\n"
        "    os.system('echo shell-noise')\n    return data.upper()\n</macro>\n"
        '<group name="i*">\ninterface {{ interface | macro("up") }}\n</group>\n'
    )

    [result] = await _parse(template, DATA)

    assert result["parsed"] == {"i": [{"interface": "GI1"}, {"interface": "GI2"}]}


async def test_output_that_names_a_file_is_text_not_a_path(tmp_path) -> None:
    secret = tmp_path / "secret"
    secret.write_text("TOPSECRET")

    [result] = await _parse("{{ line | _line_ }}\n", str(secret))

    assert "TOPSECRET" not in str(result) and str(secret) in str(result)


async def test_the_template_process_gets_no_environment(monkeypatch) -> None:
    monkeypatch.setenv("TTP_SHIM_TOKEN", "must-not-leak" * 4)
    template = (
        "<macro>\ndef env(data):\n    import os\n    return str('TTP_SHIM_TOKEN' in os.environ)\n"
        '</macro>\n<group name="g">\ninterface {{ i | macro("env") }}\n</group>\n'
    )

    [result] = await _parse(template, "interface Gi1\n")

    assert result["parsed"] == {"g": {"i": "False"}}


async def test_a_template_that_never_ends_is_killed() -> None:
    template = (
        "<macro>\ndef spin(data):\n    while True:\n        pass\n</macro>\n"
        '<group name="g">\ninterface {{ i | macro("spin") }}\n</group>\n'
    )

    results = await _parse(template, DATA, DATA, timeout=2)

    assert results == [{"parsed": None, "error": runner.STOPPED}] * 2


async def test_a_template_that_exits_the_process_is_an_error() -> None:
    template = (
        "<macro>\ndef die(data):\n    import os\n    os._exit(3)\n</macro>\n"
        '<group name="g">\ninterface {{ i | macro("die") }}\n</group>\n'
    )

    assert await _parse(template, DATA) == [{"parsed": None, "error": runner.STOPPED}]


async def test_an_oversized_answer_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(runner, "MAX_RESPONSE_BYTES", 20)

    assert await _parse(GROUPED, DATA) == [{"parsed": None, "error": runner.STOPPED}]


def _macro(body: str) -> str:
    lines = "".join(f"    {line}\n" for line in body.splitlines())
    return (
        f"<macro>\ndef probe(data):\n{lines}</macro>\n"
        '<group name="g">\ninterface {{ i | macro("probe") }}\n</group>\n'
    )


async def _probe(body: str) -> str:
    [result] = await _parse(_macro(body), "interface Gi1\n")
    assert result["error"] is None, result
    return result["parsed"]["g"]["i"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root is exempt from the process limit")
@pytest.mark.parametrize(
    "spawn",
    [
        "pid = os.fork()\nif pid == 0:\n    os.setsid()\n    os._exit(0)",
        "subprocess.Popen(['sleep', '30'], start_new_session=True)",
        "os.posix_spawn('/bin/sleep', ['sleep', '30'], {}, setsid=True)",
    ],
)
async def test_a_template_cannot_leave_a_process_behind(spawn) -> None:
    body = "\n".join(
        [
            "import os, subprocess",
            "try:",
            *[f"    {line}" for line in spawn.splitlines()],
            "except (OSError, NotImplementedError):",
            "    return 'refused'",
            "return 'spawned'",
        ]
    )

    assert await _probe(body) == "refused"


async def test_a_template_cannot_write_into_a_file(tmp_path) -> None:
    target = tmp_path / "mailbox"
    body = (
        "try:\n"
        f"    open({str(target)!r}, 'w').write('secret')\n"
        "    return 'written'\n"
        "except OSError:\n"
        "    return 'refused'"
    )

    await _parse(_macro(body), "interface Gi1\n")

    assert not target.exists() or target.read_bytes() == b""


async def test_the_request_travels_over_a_socket_not_a_pipe() -> None:
    """A pipe can be reopened through /proc by another process of the same user, a socket not."""
    body = "import os, stat\nreturn str(stat.S_ISSOCK(os.fstat(3).st_mode))"

    assert await _probe(body) == "True"


def test_the_workers_fit_into_the_container_memory() -> None:
    compose = (Path(__file__).parents[2] / "docker" / "ttp" / "docker-compose.yml").read_text()
    limit = int(re.search(r"mem_limit: (\d+)g", compose).group(1)) * 1024**3
    jobs = int(re.search(r"TTP_SHIM_MAX_CONCURRENT_JOBS: (\d+)", compose).group(1))

    # a quarter stays free for the server and the requests and answers it holds
    assert jobs * worker.MEMORY_BYTES <= limit * 3 // 4
