from sqlalchemy import BigInteger, Column, ForeignKey, Integer, String, Table, UniqueConstraint
from .base import metadata


renumber_events = Table(
    "renumber_events", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("case_id", ForeignKey("cases.id"), nullable=False, index=True),
    Column("old_tree", Integer, nullable=False),
    Column("new_tree", Integer, nullable=False),
    Column("effective_at", BigInteger, nullable=False),
    Column("source", String(32), nullable=False),
    Column("note", String(200), nullable=False, server_default=""),
    Column("created_by", String(48), nullable=False),
    Column("created_at", BigInteger, nullable=False),
    UniqueConstraint("case_id", "old_tree", "new_tree", "effective_at", name="uq_renumber_event"),
)
