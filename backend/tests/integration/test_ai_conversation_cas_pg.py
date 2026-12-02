"""Saved AI conversations: the compare-and-set on ``updated_at`` against real PostgreSQL.

The unit tests run on SQLite. Here two independent database sessions (two browser tabs) race on
one row, and the version a client sends back is the ``updated_at`` it was given, with its
microseconds, so the equality in ``update_if_unchanged`` has to hold on PostgreSQL's
``timestamptz``.
"""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

import core.database as db_mod
from models.ai_conversations import (
    AiConversationCreate,
    AiConversationDetail,
    AiConversationUpdate,
    StoredMessage,
)
from services.ai_assistant.conversation_service import AiConversationService
from services.ai_assistant.exceptions import AiConversationConflictError

pytestmark = [
    pytest.mark.integration,
    pytest.mark.postgres,
    pytest.mark.usefixtures("require_postgres"),
]


def _messages(text: str) -> list[StoredMessage]:
    return [StoredMessage(role="user", content=text)]


def _service() -> tuple[AiConversationService, object]:
    session = db_mod.SessionLocal()
    return AiConversationService.from_session(session), session


@pytest.fixture
def conversation(admin_user) -> Iterator[tuple[int, int]]:
    """One saved conversation of the admin; deleted afterwards (the table is not truncated)."""
    service, session = _service()
    try:
        created = service.create(
            admin_user.id,
            AiConversationCreate(
                surface="template_editor", subject_key="cas", messages=_messages("first")
            ),
        )
    finally:
        session.close()
    yield admin_user.id, created.id
    service, session = _service()
    try:
        service.delete(admin_user.id, created.id)
    except Exception:  # noqa: BLE001 - cleanup only; the test already reported its own failure
        session.rollback()
    finally:
        session.close()


def _detail(user_id: int, conversation_id: int) -> AiConversationDetail:
    service, session = _service()
    try:
        return service.get(user_id, conversation_id)
    finally:
        session.close()


def _save(user_id: int, conversation_id: int, version, text: str) -> AiConversationDetail:
    service, session = _service()
    try:
        return service.update(
            user_id,
            conversation_id,
            AiConversationUpdate(expected_updated_at=version, messages=_messages(text)),
        )
    finally:
        session.close()


def test_the_version_a_client_got_back_is_accepted(conversation) -> None:
    user_id, conversation_id = conversation
    version = _detail(user_id, conversation_id).updated_at

    saved = _save(user_id, conversation_id, version, "second")

    assert saved.updated_at > version
    assert _detail(user_id, conversation_id).messages[0].content == "second"


def test_a_second_tab_with_the_old_version_is_refused_and_changes_nothing(
    conversation,
) -> None:
    user_id, conversation_id = conversation
    version = _detail(user_id, conversation_id).updated_at
    _save(user_id, conversation_id, version, "tab one")

    with pytest.raises(AiConversationConflictError):
        _save(user_id, conversation_id, version, "tab two")

    assert _detail(user_id, conversation_id).messages[0].content == "tab one"


def test_a_resave_of_the_same_messages_still_moves_the_version(conversation) -> None:
    user_id, conversation_id = conversation
    version = _detail(user_id, conversation_id).updated_at

    first = _save(user_id, conversation_id, version, "first")

    assert first.updated_at != version
    with pytest.raises(AiConversationConflictError):
        _save(user_id, conversation_id, version, "first")


def test_saves_racing_with_one_version_let_exactly_one_through(conversation) -> None:
    user_id, conversation_id = conversation
    version = _detail(user_id, conversation_id).updated_at
    racers = 6
    start = Barrier(racers)

    def race(index: int) -> str:
        start.wait(timeout=10)
        try:
            _save(user_id, conversation_id, version, f"racer {index}")
        except AiConversationConflictError:
            return "conflict"
        return "saved"

    with ThreadPoolExecutor(max_workers=racers) as pool:
        outcomes = list(pool.map(race, range(racers)))

    assert outcomes.count("saved") == 1
    assert outcomes.count("conflict") == racers - 1
    assert _detail(user_id, conversation_id).messages[0].content.startswith("racer ")
