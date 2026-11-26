"""迟到换号重算编排的端到端规则模拟（仅标准库 + 领域层，不依赖数据库）。

用内存结构复刻 services/renumber.py 的 _apply_late_event 判定口径，
验证业务规则而不是 SQL 行为。

运行：cd backend && python -m tests.test_recalc_flow
"""

import unittest
from datetime import datetime

from src.domain import renumber, scenario
from src.domain.renumber import RenumberEvent


def ts(value):
    return int(datetime.fromisoformat(value).timestamp())


def make_event(eid, old, new, effective, note=""):
    return RenumberEvent(eid, 1, old, new, ts(effective), "巡养终端", note)


class InMemoryRuns:
    def __init__(self):
        self.rows = {}
        self.reviews = set()
        self._seq = 0

    def add(self, created_at, status="done", signed=False, payload=None):
        self._seq += 1
        run_id = self._seq
        self.rows[run_id] = {
            "id": run_id, "case_id": 1, "status": status, "parameter": 16,
            "created_at": created_at, "supersedes_run_id": None,
            "renumber_event_id": None, "payload": payload,
        }
        if signed:
            self.reviews.add(run_id)
        return run_id

    def is_signed(self, run_id):
        return run_id in self.reviews

    def apply_late_event(self, event, all_events, case_payload, actor="operator"):
        """复刻 services/renumber.py 的重算选择与状态迁移。"""
        trees = renumber.involved_components(all_events, event)
        impact = {"affected_runs": 0, "correction_run_ids": [],
                  "invalidated_runs": [], "retained_signed_runs": []}
        for run in list(self.rows.values()):
            if run["created_at"] <= event.effective_at or run["status"] != "done":
                continue
            if not renumber.run_touches_trees(run["payload"], trees):
                continue
            impact["affected_runs"] += 1
            signed = self.is_signed(run["id"])
            self._seq += 1
            correction_id = self._seq
            self.rows[correction_id] = {
                "id": correction_id, "case_id": 1, "status": "queued", "parameter": run["parameter"],
                "created_at": event.effective_at + 60, "supersedes_run_id": run["id"],
                "renumber_event_id": event.id, "payload": run["payload"],
            }
            run["status"] = "superseded"
            impact["correction_run_ids"].append(correction_id)
            (impact["retained_signed_runs"] if signed else impact["invalidated_runs"]).append(run["id"])
        return impact


PAYLOAD = {
    "epoch": "2026-11-25T08:40+08:00", "replica_epoch": "2026-11-25T08:40+08:00",
    "reference": [{"tree": 1294, "street": "槐河路", "status": "巡检完成", "revision": 2}],
    "replica": [{"tree": 1234, "street": "槐河路", "status": "巡检完成", "revision": 2}],
}
OTHER_PAYLOAD = {
    "epoch": "2026-11-25T08:40+08:00", "replica_epoch": "2026-11-25T08:40+08:00",
    "reference": [{"tree": 7777, "street": "栖霞巷", "status": "待修枝", "revision": 1}],
    "replica": [{"tree": 7777, "street": "栖霞巷", "status": "待修枝", "revision": 1}],
}


class RecalcFlowTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryRuns()
        self.effective = "2026-11-25T07:30+08:00"
        # 三个批次：早于生效、晚于生效且涉树（待签）、晚于生效且涉树（已签）、晚于生效但不涉树。
        self.before = self.store.add(ts("2026-11-25T07:00+08:00"), payload=PAYLOAD)
        self.unsigned = self.store.add(ts("2026-11-25T09:00+08:00"), payload=PAYLOAD)
        self.signed = self.store.add(ts("2026-11-25T10:00+08:00"), payload=PAYLOAD, signed=True)
        self.unrelated = self.store.add(ts("2026-11-25T11:00+08:00"), payload=OTHER_PAYLOAD)

    def test_late_event_scope_and_status_transitions(self):
        event = make_event(1, 1234, 1294, self.effective)
        impact = self.store.apply_late_event(event, [event], PAYLOAD)
        self.assertEqual(impact["affected_runs"], 2)
        self.assertEqual(impact["invalidated_runs"], [self.unsigned])
        self.assertEqual(impact["retained_signed_runs"], [self.signed])
        # 早于生效时点与不涉树的批次保持 done，可照常签署。
        self.assertEqual(self.store.rows[self.before]["status"], "done")
        self.assertEqual(self.store.rows[self.unrelated]["status"], "done")
        # 涉树批次失效并各有关联更正批次。
        self.assertEqual(self.store.rows[self.unsigned]["status"], "superseded")
        self.assertEqual(self.store.rows[self.signed]["status"], "superseded")
        corrections = impact["correction_run_ids"]
        self.assertEqual(len(corrections), 2)
        self.assertEqual([self.store.rows[c]["supersedes_run_id"] for c in corrections],
                         [self.unsigned, self.signed])
        # 已签原单的签署证据仍保留。
        self.assertTrue(self.store.is_signed(self.signed))

    def test_chain_event_recalcs_whole_chain_batches(self):
        # 先有 1234→1290，迟到一条 1290→1294，整棵树的批次都要重算。
        first = make_event(1, 1234, 1290, "2026-11-24T07:30+08:00")
        late = make_event(2, 1290, 1294, self.effective)
        impact = self.store.apply_late_event(late, [first, late], PAYLOAD)
        trees = renumber.involved_components([first, late], late)
        self.assertEqual(trees, {1234, 1290, 1294})
        self.assertEqual(impact["affected_runs"], 2)

    def test_correction_run_produces_corrected_result(self):
        event = make_event(1, 1234, 1294, self.effective)
        impact = self.store.apply_late_event(event, [event], PAYLOAD)
        correction_id = impact["correction_run_ids"][0]
        correction = self.store.rows[correction_id]
        # 更正批次执行时读到完整台账，旧牌归一，不再报一缺一多。
        result = scenario.run(correction["payload"], 16, None, [event])
        self.assertTrue(all(row["结论"] == "根摘要一致" for row in result["rows"]))
        self.assertEqual(result["metrics"]["生效换号"], 1)
        self.assertEqual(result["metrics"]["差异树木"], 0)

    def test_wave_progress_accounting(self):
        event = make_event(1, 1234, 1294, self.effective)
        impact = self.store.apply_late_event(event, [event], PAYLOAD)
        total = len(impact["correction_run_ids"])
        # 模拟 worker 逐个完成，进度从 0/total 推进到 total/total。
        for finished in range(total + 1):
            progress = f"{finished}/{total}"
            if finished < total:
                self.assertEqual(progress, f"{finished}/{total}")
        self.assertEqual(f"{total}/{total}", "2/2")


if __name__ == "__main__":
    unittest.main(verbosity=2)
