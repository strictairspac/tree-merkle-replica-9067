from datetime import datetime

from . import renumber
from .fixtures import FIXTURES
from .merkle import EMPTY, KeyTree, compare
from .snapshot import parse_snapshot


CONFIG = {
    "title": "青徊园护·行道树副本点验",
    "team": "青徊园护 12 人行道树巡养与离线数据组",
    "description": "巡养终端回网后先比较整段摘要，仅展开存在差异的树号区间。",
    "direction": "副本反熵与 Merkle 区间比对",
    "mechanism": "共享主键边界的稀疏 Merkle 树，按区间展开缺行、孤立行和不同版本。",
    "modules": ["巡护交班", "双侧养护快照", "分段点验", "补录核查单", "换号台账"],
    "unit": "副本点验批",
    "max_parameter": 65536,
    "parameter_label": "每个叶区间包含的树号数（1–65536）",
    "default_parameter": 16,
    "facts": ["差异区间", "差异树木", "比较摘要"],
    "palette": 10,
    "fixture": "ST-XH-1124 / 西河片区",
}


def normalize(payload):
    if not isinstance(payload, dict):
        raise ValueError("输入需为对象")
    try:
        epochs = [datetime.fromisoformat(payload.get(key, "")) for key in ("epoch", "replica_epoch")]
        if any(epoch.utcoffset() is None for epoch in epochs):
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("epoch 和 replica_epoch 须为带时区的 ISO 8601 时间") from None
    if epochs[0] != epochs[1]:
        raise ValueError("两侧基准时间不同，先导出同一水位的养护快照")
    return parse_snapshot(payload.get("reference"), "reference"), parse_snapshot(payload.get("replica"), "replica")


def validate(payload):
    normalize(payload)


def classify(reference, replica):
    if not reference:
        return "副本多行"
    if not replica:
        return "副本缺行"
    if replica.revision < reference.revision:
        return "副本版本落后"
    if replica.revision > reference.revision:
        return "副本版本超前"
    return "同代内容冲突"


def _epoch_seconds(payload):
    return int(datetime.fromisoformat(payload["epoch"]).timestamp())


def prepare_views(payload, events):
    """按快照截止时点生效的换号记录，归一两侧快照。

    终端沿用旧标牌上报时，旧号会在这里归一到当前树号，
    从而不再产生「一缺一多」的假性差异。
    """
    official, field = normalize(payload)
    epoch = payload["epoch"]
    active = renumber.effective_events(events, epoch)
    reference_view, reference_pending, reference_merged = renumber.resolve_snapshot(
        official, active, epoch, "主侧")
    replica_view, replica_pending, replica_merged = renumber.resolve_snapshot(
        field, active, epoch, "副侧")
    return (reference_view, replica_view, reference_pending + replica_pending, active,
            reference_merged + replica_merged)


def _pending_keys(pending):
    keys = set()
    for conflict in pending:
        keys.update(conflict.trees)
    return keys


def _renumber_note(conflicts, tree):
    notes = [conflict.label() for conflict in conflicts if tree in conflict.trees]
    return "；".join(notes)


def run(payload, parameter, db, events=()):
    reference_view, replica_view, pending, active, merged_pairs = prepare_views(
        payload, list(events))
    pending_keys = _pending_keys(pending)
    pending_rows = sum(len(conflict.trees) for conflict in pending)
    largest_key = max(max(reference_view, default=1), max(replica_view, default=1))
    leaf_count = 1 << ((largest_key - 1) // parameter).bit_length()
    reference = KeyTree(reference_view, parameter, leaf_count)
    replica = KeyTree(replica_view, parameter, leaf_count)
    comparison = compare(reference, replica)
    rows = []
    seen = set()

    def interval_of(tree):
        index = (tree - 1) // parameter
        official_hash = reference.levels[0].get(index, EMPTY).hex()
        replica_hash = replica.levels[0].get(index, EMPTY).hex()
        return (f"{index * parameter + 1}–{(index + 1) * parameter}",
                official_hash, replica_hash)

    for index, official_hash, replica_hash in comparison.windows:
        interval = f"{index * parameter + 1}–{(index + 1) * parameter}"
        left = {entry.tree: entry for entry in reference.bins.get(index, ())}
        right = {entry.tree: entry for entry in replica.bins.get(index, ())}
        for tree in sorted(left.keys() | right.keys()):
            a, b = left.get(tree), right.get(tree)
            note = _renumber_note(pending, tree)
            if tree in pending_keys:
                # 留两条待核实：即使其中一条与对侧一致也要列出。
                seen.add(tree)
                rows.append({
                    "区间": interval, "树号": tree,
                    "结论": "新旧号并存待核实",
                    "主侧记录": a.text() if a else None, "副侧记录": b.text() if b else None,
                    "主侧摘要": official_hash, "副侧摘要": replica_hash,
                    "换号识别": note or "同侧重号待核实",
                })
                continue
            if a == b:
                continue
            seen.add(tree)
            rows.append({
                "区间": interval, "树号": tree, "结论": classify(a, b),
                "主侧记录": a.text() if a else None, "副侧记录": b.text() if b else None,
                "主侧摘要": official_hash, "副侧摘要": replica_hash,
                "换号识别": note or None,
            })

    # 待核实但所在叶摘要恰好一致、未被差异窗口展开的树号，在此补齐。
    for conflict in pending:
        for tree in conflict.trees:
            if tree in seen:
                continue
            interval, official_hash, replica_hash = interval_of(tree)
            a = reference_view.get(tree)
            b = replica_view.get(tree)
            rows.append({
                "区间": interval, "树号": tree,
                "结论": "新旧号并存待核实",
                "主侧记录": a.text() if a else None, "副侧记录": b.text() if b else None,
                "主侧摘要": official_hash, "副侧摘要": replica_hash,
                "换号识别": conflict.label(),
            })

    rows.sort(key=lambda row: (row["树号"] is None, row["树号"] or 0))
    drift = len(rows)
    if not rows:
        rows.append({
            "区间": f"1–{leaf_count * parameter}", "树号": None, "结论": "根摘要一致",
            "主侧记录": f"{len(reference_view)} 条", "副侧记录": f"{len(replica_view)} 条",
            "主侧摘要": reference.levels[-1].get(0, EMPTY).hex(),
            "副侧摘要": replica.levels[-1].get(0, EMPTY).hex(),
            "换号识别": None,
        })
        drift = 0
    applied = [event.as_dict() for event in active]
    return {
        "summary": f"检查 {comparison.checked} 个节点摘要，{len(comparison.windows)} 个区间有差异。",
        "metrics": {
            "差异区间": len(comparison.windows), "差异树木": drift,
            "比较摘要": comparison.checked, "跳过叶区间": comparison.spared_leaves,
            "总叶区间": leaf_count, "生效换号": len(applied),
            "同体合并": merged_pairs, "待核实并存": pending_rows,
        },
        "rows": rows,
        "renumber": {
            "epoch": _epoch_seconds(payload),
            "applied_events": applied,
            "pending_conflicts": [
                {"side": conflict.side, "trees": list(conflict.trees),
                 "canonical": conflict.canonical, "reason": conflict.reason}
                for conflict in pending
            ],
        },
    }
