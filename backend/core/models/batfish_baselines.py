from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from core.models.base import Base


class BatfishBaseline(Base):
    """The approved snapshot of one Batfish network: what comparisons measure drift against.

    At most one per (source, network). The retention sweep of ``batfish-init-snapshot``
    never deletes a snapshot named here.
    """

    __tablename__ = "batfish_baselines"
    __table_args__ = (
        UniqueConstraint("source_id", "network", name="uq_batfish_baselines_source_network"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    network: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    snapshot: Mapped[str] = mapped_column(String(255), nullable=False)
    # Creation time Batfish reports for the marked snapshot: a later snapshot that reuses the
    # name is not the approved one.
    snapshot_created_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    set_by_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
