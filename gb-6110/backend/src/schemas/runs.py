from pydantic import BaseModel, Field
from src.constants.job_state import JobState


class RunInput(BaseModel):
    parameter: int = Field(strict=True, ge=1)


class RunEntry(BaseModel):
    id: int
    case_id: int
    case_title: str
    status: JobState
    parameter: int
    actor: str
    created_at: int
    finished_at: int | None
    result: dict | None
    failure: str | None
    digest: str | None
    renumber_event_id: int | None = None
    supersedes_run_id: int | None = None
    # 服务层按重算链计算：该批次被哪个更正批次取代。
    superseded_by: int | None = None
    # 更正批次的重算波次进度（如 2/3）。
    correction_progress: str | None = None
