import json
from sqlalchemy import func, insert, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert

from migrations.v001_workbench import upgrade
from src.config.resources import engine
from src.config.settings import DEMO_PASSWORD
from src.constants.roles import Role
from src.domain.renumber import parse_event
from src.domain.scenario import FIXTURES
from src.models.cases import cases
from src.models.renumber import renumber_events
from src.models.users import users
from src.utils.passwords import hash_password


def insert_new(db, table, key, values):
    if db.dialect.name == "postgresql":
        stmt = pg_insert(table).values(**values).on_conflict_do_nothing(index_elements=[key])
    else:
        stmt = mysql_insert(table).values(**values).on_duplicate_key_update(**{key: table.c[key]})
    db.execute(stmt)


def setup_schema():
    with engine.begin() as db:
        upgrade(db)


def seed():
    with engine.begin() as db:
        existing = set(db.execute(select(users.c.username)).scalars())
        for role in Role:
            if role.value not in existing:
                insert_new(db, users, "username", {
                    "username": role.value, "role": role.value, "password_hash": hash_password(DEMO_PASSWORD),
                })
        for fixture in FIXTURES:
            insert_new(db, cases, "code", {
                "code": fixture["code"], "title": fixture["title"],
                "description": fixture["description"], "payload": fixture["payload"],
                "created_by": "seed",
            })
            case_id = db.scalar(select(cases.c.id).where(cases.c.code == fixture["code"]))
            for raw in fixture.get("renumber_events", ()):
                event = parse_event(raw)
                already = db.execute(
                    select(renumber_events.c.id).where(
                        renumber_events.c.case_id == case_id,
                        renumber_events.c.old_tree == event["old_tree"],
                        renumber_events.c.new_tree == event["new_tree"],
                        renumber_events.c.effective_at == event["effective_at"],
                    )
                ).first()
                if already is None:
                    db.execute(insert(renumber_events).values(
                        case_id=case_id, created_by="seed",
                        created_at=event["effective_at"], **event))
        return {table.name: db.scalar(select(func.count()).select_from(table))
                for table in (users, cases, renumber_events)}


if __name__ == "__main__":
    setup_schema()
    print(json.dumps(seed(), sort_keys=True))
