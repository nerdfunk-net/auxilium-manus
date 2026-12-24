"""send-mail: files and report text handed on by earlier steps."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from models.mail import MailSettings
from services.artifacts import FilesystemArtifactService, InMemoryArtifactService
from tests.unit._step_helpers import call_step, make_context, make_run
from workflow_steps.common.run_files import RunFile, with_run_files
from workflow_steps.send_mail import executor as step


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list:
    messages: list = []
    settings = MailSettings(smtp_server="smtp.example.com", from_address="manus@example.com")
    monkeypatch.setattr(step, "require_session", lambda run, step_id: None)
    monkeypatch.setattr(step.MailService, "__init__", lambda self, db: None)
    monkeypatch.setattr(step.MailService, "connection", lambda self: (settings, None, None))

    async def send(connection, message, **kwargs):
        messages.append(message)

    monkeypatch.setattr(step.smtp_sender, "send_message", send)
    return messages


def _context_with_files(artifacts, *files: tuple[str, str, str, bytes]):
    async def store() -> list[RunFile]:
        return [
            RunFile(
                name=name,
                role=role,
                ref=await artifacts.store_file(
                    content=data, kind="report", run_id="run-1", media_type=media_type
                ),
            )
            for name, role, media_type, data in files
        ]

    return with_run_files(make_context(), "gen", asyncio.run(store()))


def _run(config: dict[str, Any], context, artifacts):
    base = {"to": "ops@example.com", "subject": "Report", "body": "Hello"}
    [outcome] = asyncio.run(
        call_step(
            step.execute,
            {**base, **config},
            context,
            run=make_run(),
            artifact_service=artifacts,
        )
    )
    return outcome


PDF = ("fleet.pdf", "attachment", "application/pdf", b"%PDF-1.4 x")
BODY = ("fleet.md", "body", "text/markdown", b"# Fleet report")


def test_attaches_the_files_of_earlier_steps(sent) -> None:
    artifacts = InMemoryArtifactService()

    outcome = _run({"attach_files": True}, _context_with_files(artifacts, PDF, BODY), artifacts)

    assert outcome.name == "success"
    [attachment] = sent[0].iter_attachments()
    assert (attachment.get_filename(), attachment.get_content_type()) == (
        "fleet.pdf",
        "application/pdf",
    )


def test_the_report_text_follows_the_own_body(sent) -> None:
    artifacts = InMemoryArtifactService()

    _run({"report_body": True}, _context_with_files(artifacts, BODY), artifacts)

    plain = sent[0].get_body(("plain",)).get_content()
    assert plain.index("Hello") < plain.index("# Fleet report")
    assert "<h1" in sent[0].get_body(("html",)).get_content()
    assert list(sent[0].iter_attachments()) == []


def test_body_may_be_empty_with_the_report_text(sent) -> None:
    artifacts = InMemoryArtifactService()

    outcome = _run(
        {"report_body": True, "body": ""}, _context_with_files(artifacts, BODY), artifacts
    )

    assert outcome.name == "success"


@pytest.mark.parametrize("config", [{"attach_files": True}, {"report_body": True}])
def test_nothing_to_send_is_a_failure_not_an_empty_mail(sent, config) -> None:
    outcome = _run(config, make_context(), InMemoryArtifactService())

    assert outcome.name == "failure"
    assert sent == []


def test_a_stored_file_is_not_shown_as_text(tmp_path) -> None:
    artifacts = FilesystemArtifactService(tmp_path)
    ref = asyncio.run(artifacts.store_file(content=b"\xff\x00secret", kind="report", run_id="r"))

    _, shown = artifacts.get_for_run(run_uuid="r", artifact_id=ref.artifact_id)

    assert "secret" not in shown
    assert asyncio.run(artifacts.read_bytes(ref)) == b"\xff\x00secret"
