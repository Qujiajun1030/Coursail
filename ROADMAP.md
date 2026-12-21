# ⛵ Coursail · 路线图 / Roadmap

**方向：赋予 AI 能力，而非规定 AI 的工作方式。** 业务代码决定控制流。优先验证一个能力能否独立调用、自由组合、由不同语言复用。以下目标不承诺交付日期。

**Empower AI with capabilities, not constraints.** Business code owns control flow. Evaluate independent use, composition and reuse across languages. Future milestones have no scheduled release date.

| 阶段 / Milestone | 可验证结果 / Acceptance criteria |
| --- | --- |
| 0.4 · 按需组合 / Composition | [独立 Rust 内核](core/src/lib.rs) 无 PyO3 依赖。Use Python tools directly or combine them without SQLite. [Run one task across three stacks](evaluation/README.md). |
| 0.5 · 能力发现 / Discovery | 在盲测任务中记录首次正确率、修订次数和上下文消耗。Measure whether agents can discover and combine tools without redundant implementation. |
| 0.6 · 跨语言复用 / Bindings | 从第二种宿主语言调用同一传输层，比较相同样本的输出与错误。Test a second native binding against shared fixtures. |
| 1.0 · 稳定契约 / Stability | 公布 SDK、错误类型和存储兼容策略。Test migrations, memory bounds and sustained workloads before promising stability. |

## 从 0.3 升级 / Upgrading from 0.3

`Runtime(name)` 继续保留原有持久化语义。无需迁移到 `Toolkit`。Existing durable jobs keep their state. Standalone tools and `Toolkit` are additive. The low-level Rust API is experimental.

## 从 0.2 升级 / Upgrading from 0.2

- 备份 `.flux`。不要在同一目录同时运行新旧版本。Back up the state directory before upgrading. Do not run two versions on the same state.
- 正常结算默认新增 `report.html`；`html='zh'` 选择中文，`html=None` 只保留原有机器输出。Reports are additive. `python -m coursail` still describes the SDK as JSON.
- 直接传递 `run.cursor()` 返回的数值、字符串或容器可关联游标身份。对于 `None`、布尔值或二次计算的输入，从第一批起显式传 `resume_key`，同一个键只能代表一个查询。For computed or nullable cursor inputs, use a stable per-query `resume_key` from the start. A pending 0.1 batch must first match its original input exactly.
- `cancel()` 后未提交的工作会回到待处理队列。检查 `cancel_reason` 和 `warnings`。Cancellation returns unfinished work to the queue. A cancelled run is not evidence of complete coverage.
- HTTP 错误类型支持 `requests` 常用异常；录制公开快照时先验证请求。HTTP failures support common Requests exception types. Snapshot validation happens before sending the request.
