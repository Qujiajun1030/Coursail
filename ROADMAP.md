# ⛵ Coursail · 路线图 / Roadmap

**方向：让采集脚本能交接、能重跑、能验证。** 不要求用户部署服务，也不绑定特定模型。后续里程碑是验收目标，不是发布日期或已实现功能。

**Direction: collectors that someone else can run, recover and verify.** No required server or model provider. Future milestones describe acceptance goals, not release dates or shipped features.

| 阶段 / Milestone | 用户验收 / What users should be able to verify |
| --- | --- |
| 0.2 · 原生内核 / Native runtime | SQLite work claims and atomic commits, native HTTP, JS reuse, structured reports, offline replay. 断点续采与增量交付。 |
| 0.3 · 首次体验 / Onboarding | Run a three-stage offline demo, edit a starter project, inspect HTML and JSON, diagnose dependencies. 一条命令体验失败、恢复和更新。 |
| 0.4 · 日常运维 / Operations | Inspect and retry selected work without modifying SQLite by hand. Measure memory and throughput on long runs. 支持选择性重跑和长时间负载验证。 |
| 0.5 · Agent 验收 / Agent evaluation | Evaluate independent agent-written collectors on the same fixtures for coverage, retries and cost. 用统一样本验证 AI 生成脚本的正确性与成本。 |
| 1.0 · 兼容承诺 / Stability | Publish an API and storage compatibility policy, test migrations from older versions and isolate a reusable Rust core. 验证版本迁移、稳定接口和独立内核。 |

## 从 0.2 升级 / Upgrading from 0.2

- 备份 `.flux`。不要在同一目录同时运行新旧版本。Back up the state directory before upgrading. Do not run two versions on the same state.
- 正常结算默认新增 `report.html`；`html='zh'` 选择中文，`html=None` 只保留原有机器输出。Reports are additive. `python -m coursail` still describes the SDK as JSON.
- 直接传递 `run.cursor()` 返回的数值、字符串或容器可关联游标身份。对于 `None`、布尔值或二次计算的输入，从第一批起显式传 `resume_key`，同一个键只能代表一个查询。For computed or nullable cursor inputs, use a stable per-query `resume_key` from the start. A pending 0.1 batch must first match its original input exactly.
- `cancel()` 后未提交的工作会回到待处理队列。检查 `cancel_reason` 和 `warnings`。Cancellation returns unfinished work to the queue. A cancelled run is not evidence of complete coverage.
- HTTP 错误类型支持 `requests` 常用异常；录制公开快照时先验证请求。HTTP failures support common Requests exception types. Snapshot validation happens before sending the request.
