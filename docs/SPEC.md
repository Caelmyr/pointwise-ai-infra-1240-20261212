# NHWatch 业务契约

## 读数

每条读数包含 `key`、`channel`、`batch_id`、`kind`、`value`、`calibration_revision` 和 `evidence_revision`。通道为 `A`、`B` 或 `lab`；角色为 `sample` 或 `zero`，实验室通道只接受样本。数值以非负有限精度十进制保存，`ug/L` 在接入时换算为 `mg/L`。

`(key, evidence_revision)` 是规范证据身份。相同身份与相同内容只算一次重放；相同身份与不同内容产生冲突记录，已接收值保留。

## 诊断

主表和副表分别使用同批同通道的样本减零水。在线校正值必须都在当前校准修订内。两个在线通道差值超过一致性限值时，状态为 `inconsistent`。在线通道不足或实验室留样缺失时，状态为 `blind`。三路一致时状态为 `normal`。

## 复核

复核状态为 `complete`、`awaiting-lab`、`rejected` 或 `incomplete`。保守上界取有效通道校正值最大值加固定复核裕量。缺实验室留样但两路在线校正值稳定时，复核可公开 `conditional_window`，但当前基线不会据此自动生成可执行许可。

## 许可

普通许可字段包括：

| 字段 | 含义 |
|---|---|
| `permit_id` | 许可、批次、证据和模式共同决定的稳定标识 |
| `batch_id` | 许可对应批次 |
| `mode` | `normal`、`conditional` 或 `hold` |
| `active` | 是否允许下游执行 |
| `upper_bound` | 复核保守上界 |
| `flow_limit` | 执行时可接受的最大流量 |
| `credit` | 是否产生完整排放信用 |
| `evidence_digest` | 读数规范视图摘要 |
| `calibration` | A、B、lab 完整修订映射 |
| `rule_version` | 许可规则版本 |
| `strategy` | 产生许可的证据处理策略 |

当前基线只实际签发 `normal` 许可。`hold` 条件不是可执行许可，`conditional` 策略仍明确返回不支持。

## 排口执行

执行请求必须携带许可标识、批次、声明模式、请求流量、证据摘要、主表校准修订和完整校准映射。账本校验许可活动态、批次、模式、证据与校准，随后在同一事务中插入唯一回执。超过许可流量的请求拒绝；同一许可第二次执行返回 `already-executed`。

## 持久化

SQLite 表保存读数修订、放行策略、许可和回执。数据库可为内存库或文件库；文件库关闭并重开后，策略版本、许可与回执保持可读。
