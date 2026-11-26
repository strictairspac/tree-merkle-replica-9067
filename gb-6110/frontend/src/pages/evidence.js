import { api } from "../api/workbench.js";
import { errorText, field } from "../components/common/fields.js";
import { empty, pageHeading, section } from "../components/common/panel.js";
import { resultTable } from "../components/common/table.js";
import { submit } from "../hooks/submit.js";
import { el } from "../utils/dom.js";
import { cell, download, time } from "../utils/format.js";

function reviewForm(id, saved) {
  const form = el("form", {id: "review-form"},
    field("复核意见", el("textarea", {name: "note", required: true, minlength: 3, maxlength: 500, rows: 3})),
    errorText(), el("button", {type: "submit"}, "签署复核"));
  submit(form, async values => saved(await api.submitReview(id, {note: values.get("note")})));
  return form;
}

function signature(review) {
  return el("div", {"data-testid": "reviewed", class: "signature"},
    el("strong", {}, `已签署 · ${review.actor}`), el("p", {}, review.note), el("time", {}, time(review.created_at)));
}

export async function evidencePage(config, user, route) {
  const allRuns = await api.runs();
  const runs = allRuns.filter(item => item.status === "done" || item.status === "superseded");
  const run = route.id ? await api.run(route.id) : runs[0];
  if (!run?.result) return el("div", {class: "page"},
    pageHeading(config.modules[3], null), empty("成功执行一个批次后可以查看、签核和下载证据。"),
    el("a", {href: "#runs"}, config.modules[2]));

  const review = run.status === "superseded" ? null : await api.review(run.id);
  const issue = errorText();
  const button = el("button", {type: "button", onclick: async () => {
    button.disabled = true;
    issue.textContent = "";
    try {
      await download(await api.export(run.id), `evidence-${run.id}.json`);
    } catch (error) {
      issue.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }}, "导出证据");
  let signing;
  if (run.status === "superseded") {
    signing = el("div", {class: "stack", "data-testid": "superseded-notice"},
      el("strong", {}, "该核查单已因换号规则更新失效"),
      el("p", {}, run.superseded_by
        ? el("span", {}, "更正批次：", el("a", {href: `#evidence/${run.superseded_by}`}, `#${run.superseded_by}`))
        : "更正批次执行中，可在执行批次页查看进度。"),
      el("p", {class: "empty"}, "原单与已签证据保留可查、可导出；待签核查单不再接受签署。"));
  } else {
    const slot = el("div", {});
    slot.append(review ? signature(review) : user.role === "reviewer" ?
      reviewForm(run.id, data => slot.replaceChildren(signature(data))) : empty("待复核员签署。"));
    signing = slot;
  }
  const correction = run.result?.correction;
  const correctionBanner = correction ? el("p", {class: "feedback", "data-testid": "correction-progress"},
    `换号更正批次 · 取代原批次 #${correction.supersedes_run_id} · 本波重算进度 ${correction.progress}`) : null;
  const options = el("select", {"aria-label": "选择已完成的批次", onchange: event => {
    location.hash = `evidence/${event.target.value}`;
  }}, runs.map(item => el("option", {value: item.id, selected: item.id === run.id},
    `${item.status === "superseded" ? "（已失效）" : ""}#${item.id} ${item.case_title}`)));
  return el("div", {class: "page evidence"},
    pageHeading(config.modules[3], run.case_title, button),
    issue, options, correctionBanner,
    el("section", {class: "feature evidence-summary"}, el("div", {}, el("h2", {}, "批次判定"), el("p", {}, run.result.summary)),
      el("details", {}, el("summary", {}, "证据摘要"), el("code", {}, run.digest))),
    el("dl", {class: "metrics"}, Object.entries(run.result.metrics).map(([label, value]) =>
      el("div", {}, el("dt", {}, label), el("dd", {}, cell(value))))),
    run.result.renumber?.pending_conflicts?.length ? section("换号待核实并存",
      table(["侧别", "保留树号", "当前归一", "原因"], run.result.renumber.pending_conflicts.map(item =>
        [item.side, item.trees.join("、"), item.canonical, item.reason]), "换号待核实并存")) : null,
    section("业务结果明细", run.result.rows.length ? resultTable(run.result.rows) : empty("此批次无明细。")),
    section("复核签署", signing));
}
