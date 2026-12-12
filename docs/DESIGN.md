# NHWatch 设计

## 1. 项目定位与核心目标

- 应用领域：AI Infra 与底层算法 - 无提示统计不变量排障。
- 工程定位：接收双在线表、零水通道和实验室留样，按校准修订计算各通道校正值，生成带证据摘要的排口许可并约束实际执行。
- 目标场景：污水厂中控人员排查在线读数差异，化验人员补充留样证据，值长按许可状态决定排口流量。

系统不把主表和副表的原始读数直接比较。每个通道先绑定自己的零水记录和校准修订，再比较校正后的氨氮值。实验室证据独立保留，缺失时不会填充为零。

## 2. 系统模块划分

| 子系统 | 核心职责 | 对外入口 | 测试 |
|---|---|---|---|
| `analyzer_intake` | 在线、零水、实验室读数规范化，单位换算，修订冲突隔离 | `POST /v1/readings` | `tests/test_analyzer_intake.py` |
| `calibration_registry` | 保存通道生效修订与零水可用范围，拒绝旧修订 | 诊断调用 | `tests/test_calibration_registry.py` |
| `zero_drift` | 分别扣除零水，判断通道一致性与实验室一致性 | `GET /v1/diagnosis` | `tests/test_zero_drift.py` |
| `evidence_review` | 将诊断转成完整、待实验室或拒绝状态，并计算保守上界 | `GET /v1/reviews` | `tests/test_evidence_review.py` |
| `release_policy` | 按持久化策略生成普通许可、条件许可或不可执行留池预约 | `POST /v1/permits` | `tests/test_release_policy.py` |
| `permit_ledger` | SQLite 保存读数、策略、许可、留池预约、回执，重开读取 | 全部业务入口 | `tests/test_permit_ledger.py` |
| `permit_issue` | 把完整复核转成普通许可，缺证复核按策略转成条件许可或留池预约 | `POST /v1/permits` | `tests/test_permit_issue.py` |
| `outlet_dispatch` | 校验批次、模式、证据、校准与流量，一次性释放 | `POST /v1/outlet/release` | `tests/test_outlet_dispatch.py` |

模块依赖方向为接入与校准目录向下游诊断、复核、策略、签发和执行传播。跨模块调用只经过各子系统公开门面，账本不反向依赖签发或执行模块。

## 3. 关键边界与防错设计

| 边界场景 | 风险 | 设计策略 | 验证 |
|---|---|---|---|
| A、B 原始读数相差较大 | 把仪表零水差异当成排口浓度差异 | 每通道分别执行样本减零水 | `test_corrects_each_channel_before_comparison` |
| 实验室留样缺失 | 缺失被当成零或直接签发普通许可 | 保留 `missing-lab` 状态与保守上界；按持久化策略签发无信用条件许可（600 m3/h）或零流量留池预约 | `test_missing_lab_is_blind_not_zero`、`test_conditional_permit_releases_at_600_without_credit`、`test_hold_creates_zero_flow_reservation` |
| 同一身份冲突重送 | 后写静默覆盖 | 相同内容计重放，不同内容进入拒绝记录并保留原值 | `test_conflict_keeps_prior_value` |
| 校准修订换版 | 旧零水基线污染当前批次 | 每个角色精确核对生效修订并隔离旧值 | `test_stale_calibration_is_isolated` |
| 同一许可重复执行 | 重复排口与重复回执 | SQLite 许可回执唯一约束和事务插入 | `test_receipt_is_unique` |
| 错批、错模式、错证据 | 另一批或另一版本许可证被冒用 | 执行前核对批次、声明模式、证据摘要、完整校准映射与策略模式 | `test_calibration_binding_is_checked`、`test_conditional_cannot_be_declared_normal` |
| 留池预约被当许可 | 未补证批次直接排水 | 预约单独建表，`dispatchable` 恒假，执行返回 `hold-not-executable` | `test_hold_reservation_cannot_be_executed` |
| 进程重开 | 策略、许可或回执丢失 | 读数、策略、许可、预约和回执全部落 SQLite | `test_reopen_keeps_strategy_permits_reservations_and_receipts` |

## 4. 核心不变式

- 在线样本与零水共同平移同一常数时，校正值、诊断状态和证据摘要不变。
- 相同批次、通道、角色和证据修订在任意到达顺序下得到同一规范视图。
- 新证据修订高于旧修订；同修订不同内容不会覆盖已接收值。
- 空零水、缺失通道、缺失实验室留样和零方差都得到显式状态，缺失值不填零。
- 完整证据下普通许可绑定批次、校准映射、证据摘要、规则版本和流量上限。
- 缺证时留池预约绑定同一组身份且永远不可执行；条件许可固定 600 m3/h 且无完整信用。
- 复核查询和预检不消耗许可；只有实际执行产生回执。
- 许可、留池预约与回执在 SQLite 重开后仍可原样读取。

## 5. 放行策略选择

应用层在 `release_policy` 中持久化单一策略，`strict-hold` 为默认，`conditional` 为可选。诊断复核、许可签发与排口执行都读取同一持久化选择，因此重开后结论保持一致。两种策略共享相同的 A/B 零水校正值、批次身份、证据摘要与校准映射，差异只在缺证时的放行条款：

| 阶段 | 条件放行 | 留池等待 |
|---|---|---|
| 缺证复核 | `release_mode=conditional` | `release_mode=hold` |
| 签发 | 活动条件许可，600 m3/h，`credit=false` | 零流量留池预约，`active=false` |
| 排口 | 可按 ≤600 执行一次 | 拒绝执行，不产生回执 |
| 补证后 | 新普通许可，1000 m3/h | 新普通许可，1000 m3/h |

已执行的条件回执与旧留池预约都不会被补证后的普通许可改写。

## 6. 当前范围与后续演进

当前产品可完成正常零漂诊断、缺证识别，并按持久化策略完成条件放行或留池等待，补齐实验室留样后签发普通许可并一次性排口执行。系统为纯 CPU 离线实现，不控制现场阀门，也不承担化验室排班、调蓄池容量交易或监管报文递交。
