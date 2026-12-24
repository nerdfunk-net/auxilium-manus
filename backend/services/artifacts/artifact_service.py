"""Artifact storage for workflow step content (configs, command output)."""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from uuid import uuid4

from models.workflow_context import ArtifactRef
from services.artifacts.scrub import scrub_for_storage

ContentType = str | bytes


class ArtifactService(ABC):
    """Store and resolve bulky workflow content outside the envelope."""

    @abstractmethod
    async def store(
        self,
        *,
        content: ContentType,
        kind: str,
        device_id: str,
        run_id: str,
        media_type: str = "text/plain",
    ) -> ArtifactRef:
        """Persist content and return a reference for the envelope."""

    @abstractmethod
    async def resolve(self, ref: ArtifactRef) -> str:
        """Load stored content as text; a file stored with ``store_file`` is only described."""

    @abstractmethod
    async def store_file(
        self, *, content: bytes, kind: str, run_id: str, media_type: str
    ) -> ArtifactRef:
        """Persist a binary file of the run. Its bytes are read with ``read_bytes`` only: run
        views never show them, because reading them may need more than access to the run."""

    @abstractmethod
    async def read_bytes(self, ref: ArtifactRef) -> bytes:
        """The bytes of a file stored with ``store_file``."""


def file_placeholder(size: int) -> str:
    """What a reader of text sees instead of the content of a stored file."""
    return f"[file, {size} bytes: not shown here]"


def file_ref(content: bytes, *, kind: str, media_type: str) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=str(uuid4()),
        kind=kind,
        media_type=media_type,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )


class InMemoryArtifactService(ArtifactService):
    """Ephemeral artifact backend for development and unit tests."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}
        self._files: dict[str, bytes] = {}

    async def store_file(
        self, *, content: bytes, kind: str, run_id: str, media_type: str = "text/plain"
    ) -> ArtifactRef:
        ref = file_ref(content, kind=kind, media_type=media_type)
        self._files[ref.artifact_id] = content
        return ref

    async def read_bytes(self, ref: ArtifactRef) -> bytes:
        try:
            return self._files[ref.artifact_id]
        except KeyError as exc:
            raise RuntimeError(f"Artifact not found: {ref.artifact_id}") from exc

    async def store(
        self,
        *,
        content: ContentType,
        kind: str,
        device_id: str,
        run_id: str,
        media_type: str = "text/plain",
    ) -> ArtifactRef:
        text = content.decode("utf-8") if isinstance(content, bytes) else content
        text = scrub_for_storage(kind, text)
        artifact_id = str(uuid4())
        self._store[artifact_id] = text
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return ArtifactRef(
            artifact_id=artifact_id,
            kind=kind,
            media_type=media_type,
            size_bytes=len(text.encode("utf-8")),
            sha256=digest,
        )

    async def resolve(self, ref: ArtifactRef) -> str:
        if ref.artifact_id in self._files:
            return file_placeholder(len(self._files[ref.artifact_id]))
        try:
            return self._store[ref.artifact_id]
        except KeyError as exc:
            raise RuntimeError(f"Artifact not found: {ref.artifact_id}") from exc
