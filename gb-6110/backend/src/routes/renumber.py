from fastapi import APIRouter, Depends

from src.config.resources import engine
from src.controllers.access import identity, operator
from src.controllers.workbench import new_renumber
from src.schemas.renumber import RenumberEntry, RenumberInput
from src.services import renumber

router = APIRouter(prefix="/cases/{case_id}/renumber", tags=["Renumber"])


@router.get("", response_model=list[RenumberEntry], dependencies=[Depends(identity)])
def list_events(case_id: int):
    with engine.connect() as db:
        return renumber.list_for_case(db, case_id)


@router.post("", response_model=dict, status_code=201)
def register_event(case_id: int, form: RenumberInput, user=Depends(operator)):
    return new_renumber(case_id, form, user)
