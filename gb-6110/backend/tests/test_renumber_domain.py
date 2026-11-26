"""换号领域规则单元测试（仅依赖标准库，可在无第三方依赖环境运行）。

运行：cd backend && python -m tests.test_renumber_domain
"""

import unittest
from datetime import datetime

from src.domain import renumber, scenario
from src.domain.renumber import PendingConflict, RenumberEvent
from src.domain.snapshot import parse_snapshot


def epoch_seconds(value):
    return int(datetime.fromisoformat(value).timestamp())


def event(event_id, old, new, effective, case_id=1, source="巡养终端", note=""):
    return RenumberEvent(
        id=event_id, case_id=case_id, old_tree=old, new_tree=new,
        effective_at=epoch_seconds(effective), source=source, note=note,
    )


EPOCH = "2026-11-25T08:40+08:00"
BEFORE = "2026-11-25T07:30+08:00"
AFTER = "2026-11-25T09:30+08:00"


class CanonicalMapTests(unittest.TestCase):
    def test_chain_resolves_to_one_tree(self):
        events = [event(1, 1234, 1290, "2026-11-25T07:30+08:00"),
                  event(2, 1290, 1296, "2026-11-25T07:50+08:00")]
        mapping, components = renumber.canonical_map(events, EPOCH)
        self.assertEqual(mapping[1234], 1296)
        self.assertEqual(mapping[1290], 1296)
        self.assertEqual(components, [{1234, 1290, 1296}])

    def test_future_event_ignored_at_cutoff(self):
        events = [event(1, 1234, 1294, AFTER)]
        mapping, components = renumber.canonical_map(events, EPOCH)
        self.assertEqual(mapping, {})
        self.assertEqual(components, [])
        # 到了更晚的截止时点才生效。
        mapping, _ = renumber.canonical_map(events, "2026-11-25T10:00+08:00")
        self.assertEqual(mapping[1234], 1294)

    def test_effective_boundary_is_inclusive(self):
        events = [event(1, 1, 2, EPOCH)]
        mapping, _ = renumber.canonical_map(events, EPOCH)
        self.assertEqual(mapping[1], 2)

    def test_two_chains_merging_into_one_current_number(self):
        # 1234→1290 与 1235→1290：两个旧号汇聚到同一当前号，属同一连通分量。
        events = [event(1, 1234, 1290, "2026-11-25T07:30+08:00"),
                  event(2, 1235, 1290, "2026-11-25T07:40+08:00")]
        mapping, components = renumber.canonical_map(events, EPOCH)
        self.assertEqual(mapping[1234], 1290)
        self.assertEqual(mapping[1235], 1290)
        self.assertEqual(len(components), 1)
        self.assertEqual(components[0], {1234, 1235, 1290})


class ResolveSnapshotTests(unittest.TestCase):
    def _snapshot(self, rows):
        return parse_snapshot(rows, "fixture")

    def test_old_badge_reported_by_terminal_merges_into_current(self):
        # 主账只有新号 1294；终端沿用旧号 1234，内容一致 → 归一后无差异。
        official = self._snapshot([
            {"tree": 1294, "street": "槐河路", "status": "巡检完成", "revision": 2}])
        field = self._snapshot([
            {"tree": 1234, "street": "槐河路", "status": "巡检完成", "revision": 2}])
        events = [event(1, 1234, 1294, BEFORE)]
        ref_view, ref_pending, ref_merged = renumber.resolve_snapshot(
            official, events, EPOCH, "主侧")
        rep_view, rep_pending, rep_merged = renumber.resolve_snapshot(
            field, events, EPOCH, "副侧")
        self.assertEqual(set(ref_view), {1294})
        self.assertEqual(set(rep_view), {1294})
        self.assertEqual(ref_view[1294], rep_view[1294])
        self.assertEqual(ref_pending + rep_pending, [])

    def test_same_side_coexistence_identical_content_merges(self):
        snapshot = self._snapshot([
            {"tree": 1250, "street": "栖霞巷", "status": "待修枝", "revision": 3},
            {"tree": 1296, "street": "栖霞巷", "status": "待修枝", "revision": 3}])
        events = [event(1, 1250, 1290, BEFORE), event(2, 1290, 1296, BEFORE)]
        view, pending, merged = renumber.resolve_snapshot(snapshot, events, EPOCH, "副侧")
        self.assertEqual(set(view), {1296})
        self.assertEqual(pending, [])
        self.assertEqual(merged, 1)

    def test_same_side_coexistence_different_revision_keeps_both(self):
        snapshot = self._snapshot([
            {"tree": 1260, "street": "东砖街", "status": "待复验", "revision": 1},
            {"tree": 1295, "street": "东砖街", "status": "待复验", "revision": 2}])
        events = [event(1, 1260, 1295, BEFORE)]
        view, pending, merged = renumber.resolve_snapshot(snapshot, events, EPOCH, "副侧")
        self.assertEqual(set(view), {1260, 1295})
        self.assertEqual(merged, 0)
        self.assertEqual(len(pending), 1)
        self.assertIsInstance(pending[0], PendingConflict)
        self.assertEqual(pending[0].trees, (1260, 1295))
        self.assertIn("修订号", pending[0].reason)

    def test_same_side_coexistence_different_status_keeps_both(self):
        snapshot = self._snapshot([
            {"tree": 1260, "street": "东砖街", "status": "待扶正", "revision": 2},
            {"tree": 1295, "street": "东砖街", "status": "待复验", "revision": 2}])
        events = [event(1, 1260, 1295, BEFORE)]
        view, pending, merged = renumber.resolve_snapshot(snapshot, events, EPOCH, "副侧")
        self.assertEqual(set(view), {1260, 1295})
        self.assertIn("状态", pending[0].reason)


class ScenarioRunTests(unittest.TestCase):
    def _payload(self):
        return {
            "epoch": EPOCH, "replica_epoch": EPOCH,
            "reference": [
                {"tree": 1294, "street": "槐河路", "status": "巡检完成", "revision": 2},
                {"tree": 1296, "street": "栖霞巷", "status": "待修枝", "revision": 3},
                {"tree": 1295, "street": "东砖街", "status": "待复验", "revision": 2},
            ],
            "replica": [
                # 旧牌上报，内容一致 → 不再产生一缺一多。
                {"tree": 1234, "street": "槐河路", "status": "巡检完成", "revision": 2},
                # 新旧并存且一致 → 合并。
                {"tree": 1250, "street": "栖霞巷", "status": "待修枝", "revision": 3},
                {"tree": 1296, "street": "栖霞巷", "status": "待修枝", "revision": 3},
                # 新旧并存、修订号有出入 → 两条待核实。
                {"tree": 1260, "street": "东砖街", "status": "待复验", "revision": 1},
                {"tree": 1295, "street": "东砖街", "status": "待复验", "revision": 2},
            ],
        }

    def test_run_with_renumber_events(self):
        events = [
            event(1, 1234, 1294, BEFORE),
            event(2, 1250, 1290, BEFORE),
            event(3, 1290, 1296, BEFORE),
            event(4, 1260, 1295, BEFORE),
        ]
        result = scenario.run(self._payload(), 16, db=None, events=events)
        conclusions = {row["树号"]: row["结论"] for row in result["rows"] if row["树号"]}
        # 1234/1294 同体归一后完全一致，不出现在差异里。
        self.assertNotIn(1234, conclusions)
        self.assertNotIn(1294, conclusions)
        # 1250 合并后也一致。
        self.assertNotIn(1250, conclusions)
        # 1260/1295 保留两条待核实。
        self.assertEqual(conclusions[1260], "新旧号并存待核实")
        self.assertEqual(conclusions[1295], "新旧号并存待核实")
        self.assertEqual(result["metrics"]["生效换号"], 4)
        # 仅 1250/1296 这一组同侧一致并存合并掉一条；跨侧换号归一不计同侧合并。
        self.assertEqual(result["metrics"]["同体合并"], 1)
        self.assertEqual(result["metrics"]["待核实并存"], 2)
        self.assertEqual(len(result["renumber"]["applied_events"]), 4)

    def test_future_event_does_not_change_result(self):
        payload = self._payload()
        events = [event(1, 1234, 1294, AFTER)]
        result = scenario.run(payload, 16, db=None, events=events)
        # 换号未生效，旧号 1234 仍按缺行/多行报差异。
        conclusions = {row["树号"]: row["结论"] for row in result["rows"] if row["树号"]}
        self.assertIn(1234, conclusions)
        self.assertEqual(result["metrics"]["生效换号"], 0)

    def test_baseline_fixture_without_events_unchanged(self):
        from src.domain.fixtures import FIXTURES
        baseline = next(item for item in FIXTURES if item["code"] == "ST-XH-1124")
        result = scenario.run(baseline["payload"], 16, db=None, events=[])
        trees = {row["树号"] for row in result["rows"] if row["树号"]}
        self.assertEqual(trees, {1234, 1259, 1260, 1281})
        self.assertEqual(result["metrics"]["生效换号"], 0)

    def test_renumber_fixture_resolves(self):
        from src.domain.fixtures import FIXTURES
        fixture = next(item for item in FIXTURES if item["code"] == "ST-XH-1125")
        events = [
            RenumberEvent(i + 1, 1, row["old_tree"], row["new_tree"],
                          epoch_seconds(row["effective_at"]), row["source"], row["note"])
            for i, row in enumerate(fixture["renumber_events"])
        ]
        result = scenario.run(fixture["payload"], 16, db=None, events=events)
        conclusions = {row["树号"]: row["结论"] for row in result["rows"] if row["树号"]}
        # 旧牌 1234 与连换的 1250 均被同体归一，不再报差异。
        self.assertNotIn(1234, conclusions)
        self.assertNotIn(1250, conclusions)
        self.assertNotIn(1294, conclusions)
        # 1260/1295 修订号有出入，保留两条待核实。
        self.assertEqual(conclusions.get(1260), "新旧号并存待核实")
        self.assertGreaterEqual(result["metrics"]["待核实并存"], 2)


class LateEventTests(unittest.TestCase):
    def test_involved_components_follows_chain(self):
        events = [event(1, 1250, 1290, BEFORE), event(2, 1290, 1296, BEFORE)]
        trees = renumber.involved_components(events, event(3, 1296, 1300, AFTER))
        self.assertEqual(trees, {1250, 1290, 1296, 1300})

    def test_run_touches_trees(self):
        payload = {"reference": [{"tree": 1234}], "replica": [{"tree": 1234}]}
        self.assertTrue(renumber.run_touches_trees(payload, {9999, 1234}))
        self.assertFalse(renumber.run_touches_trees(payload, {9999}))

    def test_parse_event_validation(self):
        with self.assertRaises(ValueError):
            renumber.parse_event({"old_tree": 1, "new_tree": 1, "effective_at": EPOCH})
        with self.assertRaises(ValueError):
            renumber.parse_event({"old_tree": 1, "new_tree": 2, "effective_at": "2026-11-25T08:40"})
        parsed = renumber.parse_event(
            {"old_tree": 1, "new_tree": 2, "effective_at": EPOCH, "source": "主账", "note": "x"})
        self.assertEqual(parsed["effective_at"], epoch_seconds(EPOCH))


if __name__ == "__main__":
    unittest.main(verbosity=2)
