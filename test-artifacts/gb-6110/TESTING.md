# 验收记录 · 换号识别与迟到重算

本环境未提供 Docker / MySQL / Redis 与第三方 Python 依赖，后端集成与界面联调以
领域层单元测试、重算流程模拟测试和静态引用检查替代；待具备容器环境后按文末清单复演。

## 自动化检查（本机已执行）

| 检查 | 命令 | 结果 |
|---|---|---|
| 领域规则单测（14 项） | `cd backend && python3 -m tests.test_renumber_domain` | 通过 |
| 迟到重算流程模拟（4 项） | `cd backend && python3 -m tests.test_recalc_flow` | 通过 |
| 全量后端测试 | `python3 -m unittest discover -s tests -v` | 18 项全部通过 |
| 后端语法编译 | `python3 -m compileall -q src scripts migrations tests` | 通过 |
| 前端语法 | `node --check` 遍历 `frontend/src/**/*.js` | 全部通过 |
| 跨模块名称引用 | AST 静态解析 `from ... import` 目标 | 无缺失 |

## 规则覆盖对照

| 需求口径 | 覆盖位置 | 验证用例 |
|---|---|---|
| 按快照截止时点认换号，之后生效不参与 | `domain/renumber.py::effective_events/canonical_map` | `test_future_event_ignored_at_cutoff`、`test_effective_boundary_is_inclusive` |
| 连换几次认作同一棵树 | `canonical_map` 换号链收敛 | `test_chain_resolves_to_one_tree` |
| 旧牌上报不再产生一缺一多 | `resolve_snapshot` + `scenario.run` | `test_old_badge_reported_by_terminal_merges_into_current`、`test_correction_run_produces_corrected_result` |
| 同侧并存内容/修订号相同才合并 | `resolve_snapshot` 同体合并分支 | `test_same_side_coexistence_identical_content_merges` |
| 有出入留两条待核实 | `PendingConflict` 保留原始树号 | `test_same_side_coexistence_different_revision_keeps_both`、`..._different_status_keeps_both` |
| 迟到换号只重算生效后涉树批次 | `services/renumber.py::_apply_late_event` | `test_late_event_scope_and_status_transitions` |
| 换号链上整棵树都算涉及 | `involved_components` | `test_chain_event_recalcs_whole_chain_batches` |
| 待签核查单立即失效、已签保留关联 | 状态迁移 `done → superseded` | `test_late_event_scope_and_status_transitions` |
| 不受影响的单照常签 | 候选过滤后状态保持 done | 同上（before / unrelated 断言） |
| 运行结果标出更正进度 | `services/execution.py::_correction_block` | `test_wave_progress_accounting` |

## 演示场景实跑输出（领域层，无数据库）

- ST-XH-1124（无换号基线）：差异树木 4（1234/1259/1260/1281），结论与改造前一致。
- ST-DC-1124（逆序对照）：根摘要一致，差异树木 0。
- ST-XH-1125（换号归一）：生效换号 4、同体合并 1、待核实并存 2；1234 旧牌与 1250 连换
  归一后不再报差异；1260/1295 因修订号不同保留两条「新旧号并存待核实」。

## 容器环境复演清单（待执行）

1. `cp -n .env.example .env && docker compose up -d --build --wait`。
2. operator 登录，打开 ST-XH-1125，默认参数 16 提交，确认证据页只出现 1260/1295 两条待核实。
3. reviewer 签署一个批次；再以 operator 在换号台账登记一条生效时点早于该批次创建时间、
   涉及 1234 的迟到换号。
4. 确认待签批次变为「已失效·更正中」、已签批次保留原单并出现更正关联、无关批次状态不变。
5. 等待更正批次完成，确认结果内 `correction.progress` 与界面波次进度（n/m）一致。
6. 对已失效原单调用 `/runs/{id}/export`，确认仍可导出且含原 review；对其调用签署接口确认 409。
