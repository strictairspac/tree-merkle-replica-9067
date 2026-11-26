import { api } from "../api/workbench.js";
import { errorText, field } from "../components/common/fields.js";
import { empty, pageHeading, section } from "../components/common/panel.js";
import { status } from "../components/common/status.js";
import { table } from "../components/common/table.js";
import { submit } from "../hooks/submit.js";
import { el } from "../utils/dom.js";
import { time } from "../utils/format.js";

function registerForm(caseId, onDone) {
  const form = el("form", {id: "renumber-form"},
    field("原树号", el("input", {name: "old_tree", type: "number", min: 1, max: 10000000, required: true})),
    field("新树号", el("input", {name: "new_tree", type: "number", min: 1, max: 10000000, required: true})),
    field("生效时点（带时区 ISO 8601）", el("input", {
      name: "effective_at", type: "text", required: true, placeholder: "2026-11-25T18:00+08:00",
    })),
    field("来源", el("input", {name: "source", type: "text", maxlength: 32, value: "巡养终端"})),
    field("备注", el("input", {name: "note", type: "text", maxlength: 200, placeholder: "选填"})),
    errorText(), el("button", {type: "submit"}, "登记换号并触发受影响批次重算"));
  submit(form, async values => {
    const outcome = await api.registerRenumber(caseId, {
      old_tree: Number(values.get("old_tree")),
      new_tree: Number(values.get("new_tree")),
      effective_at: values.get("effective_at"),
      source: values.get("source") || "巡养终端",
      note: values.get("note") || "",
    });
    onDone(outcome);
  });
  return form;
}

function impactPanel(impact) {
  if (!impact) return empty("登记换号后，这里展示受影响批次与更正进度。");
  if (!impact.affected_runs) {
    return el("div", {class: "stack"}, el("p", {}, "没有生效时点之后、涉及该树的批次，无需重算；规则已入账，后续批次自动按新台账识别。"));
  }
  return el("div", {class: "stack", "data-testid": "renumber-impact"},
    el("p", {}, `本次为迟到换号，影响 ${impact.affected_runs} 个批次，已生成同数量更正批次。`),
    table(["类别", "批次编号"], [
      ...impact.invalidated_runs.map(id => ["待签核查单立即失效", id]),
      ...impact.retained_signed_runs.map(id => ["已签原单保留并关联更正", id]),
      ...impact.correction_run_ids.map(id => ["更正批次（排队执行）", el("a", {href: `#runs/${id}`}, `#${id}`)]),
    ], "重算影响范围"));
}

function eventTable(events) {
  if (!events.length) return empty("该资料还没有换号记录。");
  return table(
    ["原树号", "新树号", "生效时点", "来源", "备注", "登记人"],
    events.map(item => [
      item.old_tree, item.new_tree, time(item.effective_at), item.source, item.note || "—", item.created_by,
    ]), "换号台账");
}

export async function renumberPage(config, user, route) {
  const caseList = await api.cases();
  const selected = caseList.find(item => item.id === route.id) ?? caseList.at(-1);
  if (!selected) {
    return el("div", {class: "page"},
      pageHeading(config.modules[4], null), empty("先在资料页登记一份快照资料。"));
  }
  const events = await api.renumberEvents(selected.id);
  const runs = await api.runs();
  const related = runs.filter(run => run.case_id === selected.id);
  const impactSlot = el("div", {}, impactPanel(null));
  const refreshImpact = outcome => {
    impactSlot.replaceChildren(impactPanel(outcome.impact));
    location.hash = `renumber/${selected.id}`;
  };
  const runRows = related.map(run => [
    el("a", {href: `#evidence/${run.id}`}, `#${run.id}`),
    status(run.status),
    run.supersedes_run_id ? `取代 #${run.supersedes_run_id}` : (run.superseded_by ? `被 #${run.superseded_by} 更正` : "—"),
    run.correction_progress || "—",
    time(run.created_at),
  ]);
  return el("div", {class: "page"},
    pageHeading(config.modules[4], `${selected.code} · ${selected.title}`),
    section("规则口径",
      el("p", {class: "empty"},
        "按快照截止时点认换号，连换几次也是同一棵树；同侧新旧号并存时，内容与修订号完全相同才合并，有出入保留两条待核实。迟到换号只重算生效时点后涉及该树的批次：待签核查单立即失效，已签原单保留并关联更正。")),
    el("div", {class: "split"},
      section("换号台账", eventTable(events)),
      user.role === "operator"
        ? section("登记换号记录", registerForm(selected.id, refreshImpact))
        : section("换号登记", empty("仅资料操作员可登记换号记录。"))),
    section("最近一次登记的重算影响", impactSlot),
    section("本资料批次与更正进度", runRows.length
      ? table(["批次", "状态", "更正关联", "更正波次进度", "创建时间"], runRows, "批次与更正进度")
      : empty("还没有执行批次。")));
}
