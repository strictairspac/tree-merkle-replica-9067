"""换号台账与迟到换号记录的重算编排。

迟到的换号记录登记后：
- 只挑选生效时点之后创建、且批次资料涉及该树（含整条换号链）的已完成批次；
- 未签署的核查单立即失效（superseded），已签署的保留原单和签署证据，
  同样关联到新生成的更正批次；
- 不受影响的批次照常签署，不做任何改动。
"""

from time import time

from fastapi import HTTPException
from sqlalchemy import insert, select, update

from src.constants.job_state import JobState
from src.domain import renumber
from src.domain.renumber import RenumberEvent
from src.models.cases import cases
from src.models.renumber import renumber_events
from src.models.reviews import reviews
from src.models.runs import runs
from . import audit


def _row_to_event(row):
    return RenumberEvent(
        id=row["id"], case_id=row["case_id"], old_tree=row["old_tree"],
        new_tree=row["new_tree"], effective_at=row["effective_at"],
        source=row["source"], note=row["note"],
    )


def list_for_case(db, case_id):
    query = (
        select(renumber_events)
        .where(renumber_events.c.case_id == case_id)
        .order_by(renumber_events.c.effective_at, renumber_events.c.id)
    )
    return [dict(row) for row in db.execute(query).mappings()]


def load_events(db, case_id):
    return [_row_to_event(row) for row in
            db.execute(select(renumber_events).where(renumber_events.c.case_id == case_id))
            .mappings().all()]


def register(db, case_id, form, actor):
    case = db.execute(select(cases).where(cases.c.id == case_id)).mappings().first()
    if case is None:
        raise HTTPException(404, "资料不存在")
    event_data = form.domain()
    existing = load_events(db, case_id)
    # 同一条换号重复登记直接幂等返回，不重复触发重算。
    for event in existing:
        if (event.old_tree == event_data["old_tree"]
                and event.new_tree == event_data["new_tree"]
                and event.effective_at == event_data["effective_at"]):
            return {"event": _entry(db, event.id), "impact": _empty_impact()}
    change = db.execute(insert(renumber_events).values(
        case_id=case_id, created_by=actor, created_at=int(time()), **event_data))
    event_id = change.inserted_primary_key[0]
    audit.record(db, "renumber_register", actor, "renumber_event", event_id)
    impact = _apply_late_event(db, case, event_id, actor)
    return {"event": _entry(db, event_id), "impact": impact}


def _entry(db, event_id):
    row = db.execute(select(renumber_events).where(renumber_events.c.id == event_id)).mappings().one()
    return dict(row)


def _empty_impact():
    return {
        "affected_runs": 0, "correction_run_ids": [],
        "invalidated_runs": [], "retained_signed_runs": [], "late": False,
    }


def _apply_late_event(db, case, event_id, actor):
    event = _row_to_event(
        db.execute(select(renumber_events).where(renumber_events.c.id == event_id)).mappings().one())
    all_events = load_events(db, case["case_id"])
    trees = renumber.involved_components(all_events, event)

    candidates = db.execute(
        select(runs).where(runs.c.case_id == case["case_id"]).order_by(runs.c.id)
    ).mappings().all()
    impact = _empty_impact()
    for run in candidates:
        # 只重算生效时点之后的批次；正在排队的批次执行时自然读到最新台账，不重复排队。
        # done 与已 superseded 的批次都可被新的迟到换号再次更正，重算链持续延续。
        if run["created_at"] <= event.effective_at or run["status"] not in (
                JobState.DONE, JobState.SUPERSEDED):
            continue
        if not renumber.run_touches_trees(case["payload"], trees):
            continue
        impact["affected_runs"] += 1
        signed = db.execute(
            select(reviews).where(reviews.c.run_id == run["id"])
        ).mappings().first() is not None
        correction_id = db.execute(insert(runs).values(
            case_id=run["case_id"], status=JobState.QUEUED, parameter=run["parameter"],
            actor=actor, created_at=int(time()), renumber_event_id=event_id,
            supersedes_run_id=run["id"],
        )).inserted_primary_key[0]
        db.execute(update(runs).where(runs.c.id == run["id"]).values(status=JobState.SUPERSEDED))
        impact["correction_run_ids"].append(correction_id)
        if signed:
            impact["retained_signed_runs"].append(run["id"])
        else:
            impact["invalidated_runs"].append(run["id"])
        audit.record(db, "renumber_recalc", actor, "run", correction_id)
    impact["late"] = bool(impact["affected_runs"])
    return impact
