"""Parsing, as it happens inside the one-request process."""

from __future__ import annotations

from app import runner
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


async def test_a_template_that_never_ends_is_killed_with_its_children() -> None:
    template = (
        "<macro>\ndef spin(data):\n    import subprocess\n"
        "    subprocess.Popen(['sleep', '30'])\n    while True:\n        pass\n</macro>\n"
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
