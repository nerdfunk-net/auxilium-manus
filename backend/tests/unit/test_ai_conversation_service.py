"""Saved AI conversations: owner isolation, redaction on save, caps, retention."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from core.models.ai_conversations import AiConversation
from core.models.base import Base
from core.models.users import User
from models.ai_conversations import (
    MAX_CONVERSATIONS_PER_USER,
    AiConversationCreate,
    AiConversationUpdate,
    StoredMessage,
    StoredToolChip,
)
from services.ai_assistant.conversation_service import AiConversationService
from services.ai_assistant.exceptions import (
    AiConversationConflictError,
    AiConversationLimitError,
    AiConversationNotFoundError,
    AiConversationTooLargeError,
)
from services.ai_assistant.tool_labels import TOOL_LABELS

CISCO_SECRET = "enable secret 5 $1$abcd$HASHEDVALUE123"


@pytest.fixture
def db() -> Session:
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine, tables=[User.__table__, AiConversation.__table__])
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def service(db: Session) -> AiConversationService:
    return AiConversationService.from_session(db)


def _create(
    surface: str = "workflow_editor", subject: str = "12", *messages: StoredMessage, **kw
) -> AiConversationCreate:
    return AiConversationCreate(
        surface=surface,  # type: ignore[arg-type]
        subject_key=subject,
        messages=list(messages)
        or [
            StoredMessage(role="user", content="Add a backup step"),
            StoredMessage(role="assistant", content="Done"),
        ],
        **kw,
    )


def test_create_and_get_roundtrip_with_default_title(service: AiConversationService) -> None:
    created = service.create(1, _create())

    assert created.title == "Add a backup step"
    assert created.message_count == 2
    loaded = service.get(1, created.id)
    assert [m.content for m in loaded.messages] == ["Add a backup step", "Done"]


def test_other_users_conversation_is_not_found(service: AiConversationService) -> None:
    created = service.create(1, _create())

    with pytest.raises(AiConversationNotFoundError):
        service.get(2, created.id)
    with pytest.raises(AiConversationNotFoundError):
        service.update(
            2, created.id, AiConversationUpdate(title="x", expected_updated_at=created.updated_at)
        )
    with pytest.raises(AiConversationNotFoundError):
        service.delete(2, created.id)
    assert service.list(2, surface=None, subject_key=None) == []
    assert service.get(1, created.id).id == created.id


def test_list_filters_by_surface_and_subject(service: AiConversationService) -> None:
    service.create(1, _create("workflow_editor", "12"))
    service.create(1, _create("workflow_editor", "13"))
    service.create(1, _create("template_editor", "12"))

    assert len(service.list(1, surface=None, subject_key=None)) == 3
    assert len(service.list(1, surface="workflow_editor", subject_key=None)) == 2
    only = service.list(1, surface="workflow_editor", subject_key="12")
    assert [(c.surface, c.subject_key) for c in only] == [("workflow_editor", "12")]


def test_secrets_are_redacted_before_storage(service: AiConversationService, db: Session) -> None:
    created = service.create(
        1,
        _create(
            "run_viewer",
            "",
            StoredMessage(role="user", content=f"why does this fail?\n{CISCO_SECRET}"),
            StoredMessage(
                role="assistant",
                content="see it",
                error=f"failed: {CISCO_SECRET}",
                proposal={"kind": "template", "summary": f"adds {CISCO_SECRET}"},  # type: ignore[arg-type]
            ),
            title=f"chat {CISCO_SECRET}",
        ),
    )

    raw = db.get(AiConversation, created.id)
    assert raw is not None
    stored = repr(raw.messages) + raw.title
    assert "HASHEDVALUE123" not in stored


def test_proposal_keeps_only_kind_and_summary(service: AiConversationService) -> None:
    with pytest.raises(ValueError):
        StoredMessage.model_validate(
            {
                "role": "assistant",
                "content": "x",
                "proposal": {"kind": "template", "summary": "s", "content": "full body"},
            }
        )


def test_resave_updates_messages_and_title(service: AiConversationService) -> None:
    created = service.create(1, _create())

    updated = service.update(
        1,
        created.id,
        AiConversationUpdate(
            expected_updated_at=created.updated_at,
            title="Renamed",
            messages=[
                StoredMessage(role="user", content="one"),
                StoredMessage(role="user", content="two"),
            ],
        ),
    )

    assert updated.title == "Renamed"
    assert [m.content for m in updated.messages] == ["one", "two"]


def _saved_elsewhere(db: Session, created, messages: list[dict[str, str]]) -> None:
    """Another tab saved in the meantime: new messages and a later ``updated_at``."""
    db.execute(
        update(AiConversation)
        .where(AiConversation.id == created.id)
        .values(messages=messages, updated_at=created.updated_at + timedelta(seconds=5))
    )
    db.commit()


def test_a_save_made_from_an_old_version_is_refused_and_changes_nothing(
    service: AiConversationService, db: Session
) -> None:
    # AT2-09: two tabs on one chat; the second save must not silently replace the first.
    created = service.create(1, _create())
    _saved_elsewhere(db, created, [{"role": "user", "content": "from the other tab"}])

    with pytest.raises(AiConversationConflictError):
        service.update(
            1,
            created.id,
            AiConversationUpdate(
                expected_updated_at=created.updated_at,
                messages=[StoredMessage(role="user", content="mine")],
                title="Mine",
            ),
        )

    kept = service.get(1, created.id)
    assert [m.content for m in kept.messages] == ["from the other tab"]
    assert kept.title == created.title


def test_a_save_made_from_the_current_version_goes_through_and_a_second_one_from_it_does_not(
    service: AiConversationService, db: Session
) -> None:
    created = service.create(1, _create())
    _saved_elsewhere(db, created, [{"role": "user", "content": "other"}])
    current = service.get(1, created.id)

    first = service.update(
        1,
        created.id,
        AiConversationUpdate(
            expected_updated_at=current.updated_at,
            messages=[StoredMessage(role="user", content="first")],
        ),
    )
    # the same, now stale, version once more (a double click, a second tab)
    db.execute(
        update(AiConversation)
        .where(AiConversation.id == created.id)
        .values(updated_at=first.updated_at + timedelta(seconds=5))
    )
    db.commit()
    with pytest.raises(AiConversationConflictError):
        service.update(
            1,
            created.id,
            AiConversationUpdate(
                expected_updated_at=current.updated_at,
                messages=[StoredMessage(role="user", content="second")],
            ),
        )

    assert [m.content for m in service.get(1, created.id).messages] == ["first"]


def test_a_save_touches_only_its_own_conversation_even_with_an_equal_version(
    service: AiConversationService, db: Session
) -> None:
    first = service.create(1, _create(subject="1"))
    second = service.create(1, _create(subject="2"))
    db.execute(update(AiConversation).values(updated_at=first.updated_at))  # the same version
    db.commit()

    service.update(
        1,
        first.id,
        AiConversationUpdate(
            expected_updated_at=first.updated_at,
            messages=[StoredMessage(role="user", content="only the first")],
        ),
    )

    assert [m.content for m in service.get(1, second.id).messages] == ["Add a backup step", "Done"]


def test_saving_identical_messages_still_moves_the_version(
    service: AiConversationService,
) -> None:
    created = service.create(1, _create())

    again = service.update(
        1,
        created.id,
        AiConversationUpdate(
            expected_updated_at=created.updated_at,
            messages=[
                StoredMessage(role="user", content="Add a backup step"),
                StoredMessage(role="assistant", content="Done"),
            ],
        ),
    )

    assert again.updated_at > created.updated_at


def test_a_missing_conversation_is_still_not_found_not_a_conflict(
    service: AiConversationService,
) -> None:
    with pytest.raises(AiConversationNotFoundError):
        service.update(
            1, 999, AiConversationUpdate(title="x", expected_updated_at=datetime.now(UTC))
        )


def test_the_expected_version_is_required() -> None:
    with pytest.raises(ValueError, match="expected_updated_at"):
        AiConversationUpdate(title="x")  # type: ignore[call-arg]


def test_a_saved_tool_chip_keeps_its_label(service: AiConversationService) -> None:
    chip = StoredToolChip(id="t1", name="list_devices", label="Looking through Nautobot devices")
    created = service.create(
        1,
        _create(
            "workflow_editor",
            "12",
            StoredMessage(role="user", content="q"),
            StoredMessage(role="assistant", content="a", tools=[chip]),
        ),
    )

    (loaded,) = [m for m in service.get(1, created.id).messages if m.tools]

    assert loaded.tools[0].label == "Looking through Nautobot devices"


def test_a_chip_saved_before_labels_gets_its_label_when_the_chat_is_read(
    service: AiConversationService,
) -> None:
    """Item 4: an old chat shows the activity label, not the raw tool name; an unknown name stays
    as it is (the panel shows the name), and a stored label is never replaced."""
    chips = [
        StoredToolChip(id="t1", name="list_devices"),
        StoredToolChip(id="t2", name="a_tool_that_was_removed"),
        StoredToolChip(id="t3", name="list_devices", label="kept as saved"),
    ]
    created = service.create(
        1,
        _create(
            "workflow_editor",
            "12",
            StoredMessage(role="user", content="q"),
            StoredMessage(role="assistant", content="a", tools=chips),
        ),
    )

    (loaded,) = [m for m in service.get(1, created.id).messages if m.tools]

    assert [c.label for c in loaded.tools] == [
        TOOL_LABELS["list_devices"],
        "",
        "kept as saved",
    ]


def test_a_chip_without_a_label_is_still_valid() -> None:
    assert StoredToolChip(id="t1", name="list_devices").label == ""


def test_a_tool_chip_label_is_bounded() -> None:
    with pytest.raises(ValueError, match="label"):
        StoredToolChip(id="t1", name="x", label="l" * 121)


def test_oversized_conversation_is_refused(service: AiConversationService) -> None:
    big = "x" * 19000
    messages = [StoredMessage(role="user", content=big) for _ in range(12)]

    with pytest.raises(AiConversationTooLargeError):
        service.create(1, _create("inventory", "", *messages))


def test_per_user_limit(service: AiConversationService, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("services.ai_assistant.conversation_service.MAX_CONVERSATIONS_PER_USER", 2)
    service.create(1, _create())
    service.create(1, _create())
    with pytest.raises(AiConversationLimitError):
        service.create(1, _create())
    # Another user is unaffected.
    service.create(2, _create())
    assert MAX_CONVERSATIONS_PER_USER >= 1


def test_delete_removes_the_row(service: AiConversationService) -> None:
    created = service.create(1, _create())
    service.delete(1, created.id)
    with pytest.raises(AiConversationNotFoundError):
        service.get(1, created.id)


def test_retention_purges_only_stale_rows(service: AiConversationService, db: Session) -> None:
    old = service.create(1, _create())
    fresh = service.create(1, _create())
    db.execute(
        update(AiConversation)
        .where(AiConversation.id == old.id)
        .values(updated_at=datetime.now(UTC) - timedelta(days=100))
    )
    db.commit()

    assert service.purge_older_than_days(0) == 0
    assert service.purge_older_than_days(90) == 1
    assert service.get(1, fresh.id).id == fresh.id
    with pytest.raises(AiConversationNotFoundError):
        service.get(1, old.id)


def test_prepare_rejects_oversized_input_before_redacting(
    service: AiConversationService, monkeypatch: pytest.MonkeyPatch
) -> None:
    from services.ai_assistant import conversation_service as mod
    from services.ai_assistant.redaction import Redactor

    def boom(self, text):  # pragma: no cover - must not run
        raise AssertionError("redact() must not be called for oversized input")

    monkeypatch.setattr(Redactor, "redact", boom)
    big = [mod.StoredMessage(role="user", content="x" * 19000) for _ in range(12)]
    with pytest.raises(mod.AiConversationTooLargeError):
        mod.AiConversationService._prepare(big)


def test_a_device_command_proposal_can_be_saved_as_kind_and_summary_only() -> None:
    stored = StoredMessage.model_validate(
        {
            "role": "assistant",
            "content": "Asked to run it.",
            "proposal": {"kind": "device_command", "summary": "show running-config on LAB"},
        }
    )

    assert stored.proposal is not None and stored.proposal.kind == "device_command"
    with pytest.raises(ValueError):
        StoredMessage.model_validate(
            {
                "role": "assistant",
                "content": "x",
                "proposal": {"kind": "device_command", "summary": "s", "token": "signed"},
            }
        )
