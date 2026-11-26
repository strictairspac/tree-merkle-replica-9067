from enum import StrEnum


class JobState(StrEnum):
    QUEUED = "queued"
    DONE = "done"
    FAILED = "failed"
    # 受迟到换号记录影响、已被更正批次取代：待签核查单立即失效；
    # 已签的保留原单与签署证据，仅关联到更正批次。
    SUPERSEDED = "superseded"
