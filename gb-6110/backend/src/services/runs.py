from time import time

from fastapi import HTTPException
from sqlalchemy import insert, select

from src.constants.job_state import JobState
from src.domain.scenario import CONFIG
from src.models.cases import cases
from src.models.runs import runs
from . import audit, cases as case_service


def query():
    return select(runs, cases.c.title.label("case_title")).join(cases, cases.c.id == runs.c.case_id)


def _decorate(db, rows):
    """附加重算链派生信息：原批次被哪个更正批次取代、更正波次进度。"""
    rows = [dict(row) for row in rows]
    for row in rows:
        correction = (row.get("result") or {}).get("correction")
        row["correction_progress"] = correction["progress"] if correction else None
        if row["supersedes_run_id"] is not None:
            row["superseded_by"] = None
            continue
        row["superseded_by"] = db.scalar(
            select(runs.c.id).where(runs.c.supersedes_run_id == row["id"]).limit(1))
    return rows


def get(db, run_id):
    run = db.execute(query().where(runs.c.id == run_id)).mappings().first()
    if run is None:
        raise HTTPException(404, "执行批次不存在")
    return _decorate(db, [run])[0]


def list_entries(db):
    rows = db.execute(query().order_by(runs.c.id.desc()).limit(100)).mappings().all()
    return _decorate(db, rows)


def enqueue(db, case_id, parameter, actor):
    if parameter > CONFIG["max_parameter"]:
        raise HTTPException(422, f"参数不能超过 {CONFIG['max_parameter']}")
    case_service.get(db, case_id)
    change = db.execute(insert(runs).values(
        case_id=case_id, status=JobState.QUEUED, parameter=parameter, actor=actor, created_at=int(time())
    ))
    run_id = change.inserted_primary_key[0]
    audit.record(db, "enqueue", actor, "run", run_id)
    return get(db, run_id)
