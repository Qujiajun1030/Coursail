# 原生持久化：工作、数据和断点如何一起提交

`native/src/store.rs` 实现内部接口 `coursail._native.Store`。业务代码继续使用 `Runtime`、`run.submit()`、`dataset.put()` 和 `run.checkpoint()`，不需要自行创建数据库或连接。这里记录的是 SDK 与 Rust 之间的约定。

## 运行与批次

一次脚本执行是一个 **Run**，一次完整的采集工作是一个 **Batch**。同一批次可以跨多次执行恢复。`records` 按数据集和键保存最新记录，`changes.run` 沿用历史列名，但保存的是传给 `commit` 的批次标识。**同批次内所有提交都应使用相同标识**，不能在恢复时把新 Run ID 和旧 Batch ID 混用。未调用调度器的独立直接写入可用当前 Run ID 作为批次标识。

Python SDK 先初始化和迁移 `state.sqlite`，维护任务互斥、批次签名与重启恢复，并负责查询和导出。Rust 通过独立读写连接访问同一个文件，不建表。请在调用 Store 之前先提交 Python 侧写事务，避免两个连接互相等待。数据库沿用 SDK 设置的 WAL 模式；Store 连接指定 `synchronous=FULL` 和 5 秒锁等待时间。每个 Store 内部串行使用连接，等待和执行 SQL 时释放 Python GIL。

## 工作状态

1. `Store(path)` 打开已有数据库。`claim(batch, limit)` 在 `BEGIN IMMEDIATE` 事务中按优先级从高到低、同优先级按 ID 从小到大批量领取 `pending` 工作，并将其改成 `running`。返回 `(id, handler, payload, attempts)` 列表，`payload` 保持原始 JSON 字符串。`limit=0` 或无任务时返回空列表。
2. 成功：`commit(work_id, batch, buffer_json)` 将整份缓冲区和 `running → done` 一起提交，清空上次的诊断。`work_id=None` 可直接提交缓冲区，不变更工作状态。未配置记录预算时，同一轮已完成的成功工作使用 `commit_group(ids, batch, actions)` 共享一个事务；任何成员状态异常会使整组回滚。
3. 重新排队、最终失败或业务跳过：丢弃原工作缓冲区，调用 `finish(id, status, diagnostic_json)`。一次 SQL 更新 `status`、`attempts + 1` 和诊断字符串。仅接受 `pending`、`failed`、`skipped`，仅更新 `running` 工作。`attempts` 表示历史未成功结算次数，不包括最终成功尝试。
4. 退出前调用 `close()` 释放 SQLite 连接，可以重复调用。关闭后再读写会抛出 `RuntimeError`。

## 缓冲区协议

`buffer_json` 是对如下 Python 列表做一次 `json.dumps()` 的结果。键、记录、游标、错误和工作负载已经由 SDK 序列化为字符串，Rust 不对内部 JSON 再次编码。优先级为有符号 64 位整数。

```python
buffer = [
    ['data', ['products', '17', '{"id":17,"name":"Tea"}']],
    ['cursor', ['page', '3']],
    ['work', ['batch-42', 'listing', '3', '3', 0]],
    ['invalid', ['products', '{"reason":"missing_name"}', '{"id":18}']],
]
```

| 动作 | 写入规则 |
| --- | --- |
| `data` | 按 `(dataset,k)` 比较已编码的 `body`，同内容不写入；新增或变化时同时写 `records` 和 `changes`。同批次同键的变更行保留最后一份内容。 |
| `cursor` | 按 `name` 更新 `checkpoints.value`。同一游标应使用顺序写入者，避免较晚提交的旧页把进度倒退。 |
| `work` | 只允许同批次子工作。按 `(batch,handler,k)` 去重，重复工作保留第一次提交的输入及优先级。 |
| `invalid` | 将 `(batch,dataset,error,body)` 追加到 `rejects`，不计入有效写入数。 |

`commit` 只在事务提交后返回 `(inserted, updated, unchanged)`。计数按写入动作，不按不同主键数量，也不包括隔离数据。未知动作、参数形状错误、跨批次子工作、非运行中的父工作或 SQL 失败都会使本次提交整体失败。格式和状态错误为 `ValueError`，SQLite 和连接错误为 `RuntimeError`。

## 恢复边界与测试

进程在领取后、提交前退出时，SDK 下次恢复将遗留的 `running` 工作重新排队。该工作的暂存数据、游标和子工作不会部分出现。提交后退出时，已完成工作无需重跑。对外部 HTTP 调用、用户文件、第三方服务等副作用不提供恰好一次保证；业务代码应允许重复执行。原生 Store 不是分布式租约或超时重领服务。

在项目根目录运行 `cargo test --manifest-path native/Cargo.toml store::tests`，验证优先级与重试、数据计数与变更、失败整体回滚及关闭连接。构建环境须具备当前项目的 Rust、PyO3 和 SQLite 编译依赖。
