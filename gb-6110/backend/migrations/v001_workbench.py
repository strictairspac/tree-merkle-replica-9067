from sqlalchemy import inspect, text

from src.models import audit, cases, renumber, reviews, runs, users  # Register the tables.
from src.models.base import metadata

_RUN_COLUMNS = {
    "renumber_event_id": "ALTER TABLE runs ADD COLUMN renumber_event_id INTEGER NULL "
                         "REFERENCES renumber_events(id)",
    "supersedes_run_id": "ALTER TABLE runs ADD COLUMN supersedes_run_id INTEGER NULL "
                         "REFERENCES runs(id)",
}


def upgrade(connection):
    # 表结构以声明式模型为准；全新环境一次建好。
    metadata.create_all(connection)
    # 已存在的 v1 库补齐换号重算所需列（纯增量、幂等）。
    existing = {column["name"] for column in inspect(connection).get_columns("runs")}
    for name, statement in _RUN_COLUMNS.items():
        if name not in existing:
            connection.execute(text(statement))
    existing_indexes = {index["name"] for index in inspect(connection).get_indexes("runs")}
    if "ix_runs_supersedes_run_id" not in existing_indexes:
        connection.execute(text("CREATE INDEX ix_runs_supersedes_run_id ON runs (supersedes_run_id)"))
