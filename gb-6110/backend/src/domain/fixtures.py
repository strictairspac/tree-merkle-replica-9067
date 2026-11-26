from itertools import cycle


def _reference():
    streets = cycle(["槐河路", "栖霞巷", "东砖街"])
    return [
        {"tree": tree, "street": next(streets), "status": "巡检完成", "revision": 2}
        for tree in range(1233, 1281)
    ]


def _replica(reference):
    replica = [{**row} for row in reference if row["tree"] != 1259]
    next(row for row in replica if row["tree"] == 1234).update(status="待扶正", revision=1)
    next(row for row in replica if row["tree"] == 1260).update(status="待复验")
    replica.append({"tree": 1281, "street": "东砖街", "status": "待修枝", "revision": 1})
    return list(reversed(replica))


REFERENCE = _reference()


def _renumber_reference():
    """主账侧：1234 已换牌为 1294，1250 连续换牌两次到 1296，1260 换牌为 1295。"""
    rows = [{**row} for row in REFERENCE]
    for row in rows:
        if row["tree"] == 1234:
            row["tree"] = 1294
        elif row["tree"] == 1250:
            row["tree"] = 1296
        elif row["tree"] == 1260:
            row["tree"] = 1295
    return rows


def _renumber_replica(reference):
    """终端侧：1234 沿用旧牌上报；1250 新旧号并存且内容一致（应合并）；
    1260 新旧号并存但修订号不同（留两条待核实）。"""
    rows = [{**row} for row in reference]
    # 1234 终端仍是旧号，内容与主账一致。
    next(row for row in rows if row["tree"] == 1234).update(status="巡检完成", revision=2)
    # 1250：终端同时挂着旧牌 1250 和新牌 1296，内容、修订号相同。
    rows.append({**next(row for row in rows if row["tree"] == 1250), "tree": 1296})
    # 1260：终端新旧号并存，旧号修订号落后，内容有出入，须待核实。
    old_1260 = {**next(row for row in rows if row["tree"] == 1260), "tree": 1260, "revision": 1}
    next(row for row in rows if row["tree"] == 1260).update(tree=1295, revision=2)
    rows.append(old_1260)
    return list(reversed(rows))


RENUMBER_EVENTS = [
    {"old_tree": 1234, "new_tree": 1294,
     "effective_at": "2026-11-25T07:30+08:00", "source": "主账换牌", "note": "标牌损坏更换"},
    {"old_tree": 1250, "new_tree": 1290,
     "effective_at": "2026-11-25T07:40+08:00", "source": "主账换牌", "note": "第一次换号"},
    {"old_tree": 1290, "new_tree": 1296,
     "effective_at": "2026-11-25T07:50+08:00", "source": "主账换牌", "note": "连换第二次，仍为同一棵树"},
    {"old_tree": 1260, "new_tree": 1295,
     "effective_at": "2026-11-25T08:05+08:00", "source": "巡养终端", "note": "现场换牌回传"},
]


FIXTURES = [
    {
        "code": "ST-XH-1124",
        "title": "西河片区晨班副本点验",
        "description": "核对 48 株现场巡检副本，定位旧版、缺株、孤立行与同版冲突。",
        "payload": {
            "epoch": "2026-11-24T08:40+08:00",
            "replica_epoch": "2026-11-24T08:40+08:00",
            "reference": REFERENCE,
            "replica": _replica(REFERENCE),
        },
    },
    {
        "code": "ST-DC-1124",
        "title": "东城调序后保持一致",
        "description": "终端将同一快照按逆序导出，两边的 Merkle 根仍然一致。",
        "payload": {
            "epoch": "2026-11-24T09:15+08:00",
            "replica_epoch": "2026-11-24T09:15+08:00",
            "reference": REFERENCE[:6],
            "replica": list(reversed(REFERENCE[:6])),
        },
    },
    {
        "code": "ST-XH-1125",
        "title": "西河换号后同体归一",
        "description": "终端沿用旧标牌上报，按截止时点认换号；连换认作同一棵树，"
                       "同侧并存内容一致才合并，有出入留两条待核实。",
        "payload": {
            "epoch": "2026-11-25T08:40+08:00",
            "replica_epoch": "2026-11-25T08:40+08:00",
            "reference": _renumber_reference(),
            "replica": _renumber_replica(REFERENCE),
        },
        "renumber_events": RENUMBER_EVENTS,
    },
]
