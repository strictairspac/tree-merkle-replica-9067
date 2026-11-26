from pydantic import BaseModel, Field

from src.domain.renumber import parse_event


class RenumberInput(BaseModel):
    old_tree: int = Field(strict=True, ge=1, le=10_000_000)
    new_tree: int = Field(strict=True, ge=1, le=10_000_000)
    effective_at: str = Field(description="带时区的 ISO 8601 生效时点")
    source: str = Field(default="巡养终端", min_length=1, max_length=32)
    note: str = Field(default="", max_length=200)

    def domain(self):
        return parse_event(self.model_dump())


class RenumberEntry(BaseModel):
    id: int
    case_id: int
    old_tree: int
    new_tree: int
    # 入库后统一为 Unix 秒；前端按时间格式化展示。
    effective_at: int
    source: str
    note: str
    created_by: str
    created_at: int
