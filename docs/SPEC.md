# NHWatch 业务契约

## 读数

每条读数包含 `key`、`channel`、`batch_id`、`kind`、`value`、`calibration_revision` 和 `evidence_revision`。通道为 `A`、`B` 或 `lab`；角色为 `sample` 或 `zero`，实验室通道只接受样本。数值以非负有限精度十进制保存，`ug/L` 在接入时换算为 `mg/L`。

`(key, evidence_revision)` 是规范证据身份。相同身份与相同内容只算一次重放；相同身份与不同内容产生冲突记录，已接收值保留。同一批次/通道/角色若存在多个 key，则以证据修订较高者、再以 key 字典序较小者作为规范读数，与到达顺序无关。

## 零水校正与诊断

主表和副表分别使用同批同通道的样本减零水；A、B 的原始读数从不直接比较。零水状态显式暴露，绝不填零：

| 零水状态 | 含义 |
|---|---|
| `single-observation` | 只有一条非零零水，可作锚点 |
| `varying` / `zero-variance` | 多条零水；方差为 0 表示重复同一值 |
| `empty-zero` | 零水记录为 0，无法承担漂移锚点 |
| `missing-zero` | 缺少该通道零水 |

在线校正值必须都在当前校准修订内。两个在线通道差值超过一致性限值时状态为 `inconsistent`；在线通道不足、零水不可用或实验室留样缺失时状态为 `blind`（原因分别为 `missing-channel`、`empty-zero`、`missing-zero`、`missing-lab`）；三路一致时状态为 `normal`。

证据摘要只对“值相对本通道零水锚点”的偏移做摘要，因此样本与零水共同平移同一常数时，校正值、诊断状态与证据摘要都保持不变；实验室值没有零水通道，仍按绝对值参与摘要。

## 复核

复核状态为 `complete`、`awaiting-lab`、`rejected` 或 `incomplete`。保守上界取有效通道校正值最大值加固定复核裕量。缺实验室留样但两路在线校正值稳定时公开 `conditional_window`。复核同时输出 `strategy` 与 `release_mode`（`normal`、`conditional` 或 `hold`），该结论只来自诊断与当前持久化策略，不消耗批次资格。

## 放行策略

策略是进程级、持久化的单一选择，同时作用于复核、签发与排口执行：

| 策略 | 完整证据 | 缺实验室留样且在条件窗口内 |
|---|---|---|
| `strict-hold`（默认） | 普通许可 | `hold` 留池预约，不可执行 |
| `conditional` | 普通许可 | `conditional` 条件许可，限 600 m3/h、无完整信用 |

策略修订单调递增；规则版本不得回退。重启后策略、许可/预约、证据摘要、校准映射与回执原样可读。

## 许可与留池预约

普通许可与条件许可字段：

| 字段 | 含义 |
|---|---|
| `permit_id` | 许可、批次、证据、模式与策略共同决定的稳定标识 |
| `batch_id` | 许可对应批次 |
| `mode` | `normal`、`conditional` 或 `hold` |
| `active` | 是否允许下游执行 |
| `upper_bound` | 复核保守上界 |
| `flow_limit` | 执行时可接受的最大流量（普通 1000，条件 600，留池 0） |
| `credit` | 是否产生完整排放信用（仅普通许可为真） |
| `evidence_digest` | 读数规范视图摘要 |
| `calibration` | A、B、lab 完整修订映射 |
| `rule_version` | 许可规则版本 |
| `strategy` | 产生许可的证据处理策略 |
| `expected_evidence` | 待补证角色，缺证时为 `lab:sample` |

`hold` 以独立的留池预约表持久化，绑定批次、证据摘要、校准映射、期望补证与规则版本；它可查询但 `dispatchable` 恒为假，不能产生排水回执，也不能自行升级为可执行许可。实验室补证后必须重新签发普通许可。

## 排口执行

执行请求必须携带许可标识、批次、声明模式、请求流量、证据摘要、主表校准修订和完整校准映射。账本校验许可活动态、批次、模式、证据、完整校准与流量，随后在同一事务中插入唯一回执。拒绝条件包括：错批、旧校准、旧证据、条件许可冒用普通许可、留池预约直接执行、超过许可流量、同一许可重复执行。普通与条件许可各自只能产生一次实际回执；回执记录 `declared_mode` 与 `credit`，已执行的条件回执不会被补证后的普通许可改写。

## HTTP 与 CLI

主要端点：`POST /v1/readings`、`GET /v1/diagnosis`、`GET /v1/reviews`、`POST|GET /v1/permits`、`GET /v1/reservations`、`GET|POST /v1/policy`、`POST /v1/outlet/preflight`、`POST /v1/outlet/release`、`GET /v1/receipts`。CLI 提供 `demo`/`run`、`bench`、`fuzz`、`snapshot`、`serve` 和 `policy`；策略可用 `--strategy` 或 `policy --set` 持久化。

## 持久化

SQLite 表保存读数修订、放行策略、许可、留池预约和回执。数据库可为内存库或文件库；文件库关闭并重开后，策略版本、许可或预约、证据摘要、校准映射与已有回执保持可读；旧表结构在打开时自动补齐新列。
