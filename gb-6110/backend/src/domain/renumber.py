"""树木换号（标牌更换）领域规则。

规则口径：

1. 换号记录带生效时点；点验只认快照截止时点（含）之前已经生效的换号，
   截止时点之后生效的记录不参与本次比对。
2. 同一棵物理树连续换号多次，按换号链归一到同一个树号（生效时点处的当前号），
   整条链始终认作同一棵树。
3. 同一侧（主侧或终端侧）快照中新旧号并存时，只有内容（路段、状态）与修订号
   完全相同才合并为一条；任何一项有出入就保留两条并标记待人工核实，不做自动合并。
4. 迟到的换号记录只触发「生效时点之后、且涉及该树」的批次重算，其余批次保持原状。
"""

from dataclasses import dataclass
from datetime import datetime

from .snapshot import Entry


@dataclass(frozen=True)
class RenumberEvent:
    id: int
    case_id: int
    old_tree: int
    new_tree: int
    effective_at: int  # Unix 秒
    source: str
    note: str

    def as_dict(self):
        return {
            "id": self.id,
            "case_id": self.case_id,
            "old_tree": self.old_tree,
            "new_tree": self.new_tree,
            "effective_at": self.effective_at,
            "source": self.source,
            "note": self.note,
        }


@dataclass(frozen=True)
class PendingConflict:
    """同一侧新旧号并存、内容或修订号不一致，须保留两条待核实。"""

    side: str
    trees: tuple
    canonical: int
    reason: str

    def label(self):
        return f"{self.side}新旧号并存（{'、'.join(str(t) for t in self.trees)}）待核实：{self.reason}"


def _to_epoch(value):
    """把带时区的 ISO 8601 时间或整型秒数统一转成 Unix 秒。"""
    if type(value) is int:
        return value
    if not isinstance(value, str):
        raise ValueError("生效时点须为带时区的 ISO 8601 时间")
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("生效时点须为带时区的 ISO 8601 时间") from None
    if moment.utcoffset() is None:
        raise ValueError("生效时点须带时区")
    return int(moment.timestamp())


def parse_event(row):
    if not isinstance(row, dict):
        raise ValueError("换号记录必须是对象")
    old_tree, new_tree = row.get("old_tree"), row.get("new_tree")
    if type(old_tree) is not int or not 1 <= old_tree <= 10_000_000:
        raise ValueError("原树号须为 1 至 10000000 的整数")
    if type(new_tree) is not int or not 1 <= new_tree <= 10_000_000:
        raise ValueError("新树号须为 1 至 10000000 的整数")
    if old_tree == new_tree:
        raise ValueError("换号记录的原树号与新树号不能相同")
    source = row.get("source", "巡养终端")
    if not isinstance(source, str) or not source or len(source) > 32:
        raise ValueError("来源须为 1 至 32 位字符串")
    note = row.get("note", "")
    if not isinstance(note, str) or len(note) > 200:
        raise ValueError("备注最多 200 字")
    return {
        "old_tree": old_tree,
        "new_tree": new_tree,
        "effective_at": _to_epoch(row.get("effective_at")),
        "source": source,
        "note": note,
    }


def validate_event(row):
    parse_event(row)


def effective_events(events, epoch):
    """只保留在快照截止时点（含）之前生效的换号记录，并按生效时点排序。"""
    cutoff = _to_epoch(epoch)
    return sorted((event for event in events if event.effective_at <= cutoff),
                  key=lambda event: (event.effective_at, event.id))


def canonical_map(events, epoch):
    """构建截至某时点的树号归一映射。

    换号链按生效时点顺序传递：1234→1235、1235→1290 都生效后，
    1234、1235、1290 归一到同一个当前号 1290，即同一棵物理树。
    返回 (映射, 连通分量列表)，分量用于判定批次是否涉及该树。
    """
    mapping = {}
    components = []

    def resolve(tree):
        seen = set()
        while tree in mapping and tree not in seen:
            seen.add(tree)
            tree = mapping[tree]
        return tree

    for event in effective_events(events, epoch):
        target = resolve(event.new_tree)
        affected = {event.old_tree, event.new_tree, target}
        affected.update(node for node, canon in mapping.items() if canon == target)
        mapping[event.old_tree] = target
        if event.new_tree != target:
            mapping[event.new_tree] = target
        for node in affected:
            mapping[node] = target
        merged = None
        for component in components:
            if component & affected:
                if merged is None:
                    component.update(affected)
                    merged = component
                else:
                    merged.update(component)
                    component.clear()
        if merged is None:
            components.append(set(affected))
    # 重新收敛一遍，保证所有链上节点都指向最终当前号。
    for node in list(mapping):
        mapping[node] = resolve(node)
    components = [component for component in components if component]
    return mapping, components


def _same_content(left, right):
    return (left.street == right.street and left.status == right.status
            and left.revision == right.revision)


def resolve_snapshot(snapshot, events, epoch, side):
    """按截止时点的换号规则归一单侧快照。

    返回 (归一后的树号 -> Entry, 待核实冲突列表, 同体合并条目数)。
    - 新旧号并存且内容、修订号完全相同：合并为一条（采用当前号），
      每合并掉一条原始记录计一次同体合并。
    - 有出入：两条都保留（沿用各自原始树号），登记 PendingConflict，不计合并。
    """
    mapping, _ = canonical_map(events, epoch)
    groups = {}
    untouched = {}
    for tree, entry in snapshot.items():
        canon = mapping.get(tree, tree)
        if canon == tree and tree not in mapping:
            untouched[tree] = entry
        else:
            groups.setdefault(canon, []).append(entry)

    resolved = dict(untouched)
    pending = []
    merged = 0
    for canon, entries in sorted(groups.items()):
        if len(entries) == 1:
            entry = entries[0]
            resolved[canon] = Entry(canon, entry.street, entry.status, entry.revision)
            continue
        first = entries[0]
        if all(_same_content(first, other) for other in entries[1:]):
            # 内容与修订号完全相同，合并为当前号一条。
            resolved[canon] = Entry(canon, first.street, first.status, first.revision)
            merged += len(entries) - 1
            continue
        reason = _conflict_reason(entries)
        conflict = PendingConflict(
            side=side,
            trees=tuple(sorted(entry.tree for entry in entries)),
            canonical=canon,
            reason=reason,
        )
        pending.append(conflict)
        # 有出入则保留原始两条（或多条），不自动合并。
        for entry in entries:
            resolved[entry.tree] = entry
    return resolved, pending, merged


def _conflict_reason(entries):
    details = []
    if len({entry.street for entry in entries}) > 1:
        details.append("路段不同")
    if len({entry.status for entry in entries}) > 1:
        details.append("状态不同")
    if len({entry.revision for entry in entries}) > 1:
        details.append("修订号不同")
    return "、".join(details) or "内容有出入"


def involved_components(events, new_event):
    """一条换号记录涉及的全部树号（沿已有换号链展开的连通分量）。"""
    seed = {new_event.old_tree, new_event.new_tree}
    for event in events:
        if event.old_tree in seed or event.new_tree in seed:
            seed.add(event.old_tree)
            seed.add(event.new_tree)
    # 再扫一遍吸收间接相连的链。
    changed = True
    while changed:
        changed = False
        for event in events:
            if (event.old_tree in seed or event.new_tree in seed) and (
                event.old_tree not in seed or event.new_tree not in seed
            ):
                seed.add(event.old_tree)
                seed.add(event.new_tree)
                changed = True
    return seed


def run_touches_trees(payload, trees):
    """批次资料里是否出现过这组树号（主侧或终端侧任一侧）。"""
    for key in ("reference", "replica"):
        for row in payload.get(key, ()):
            if isinstance(row, dict) and row.get("tree") in trees:
                return True
    return False
