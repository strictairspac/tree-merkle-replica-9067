export const States = Object.freeze({
  queued: "等待执行", done: "已完成", failed: "执行失败", superseded: "已失效·更正中",
});

export const Actions = Object.freeze({
  create_case: "登记资料", enqueue: "提交执行", done: "执行完成", failed: "执行失败", review: "复核签署",
  renumber_register: "登记换号", renumber_recalc: "换号重算",
});
