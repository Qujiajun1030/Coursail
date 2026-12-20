# Coursail

[English](README.md) · **简体中文**

**面向 AI Agent 的单机数据采集框架。** 用普通 Python 函数决定采什么、怎么采。Coursail 负责调度工作、保存进度，并告诉你这次运行新增、更新了多少条数据，哪些工作仍然失败。

无需继承 Spider，也不用启动后台服务。一个工作可以是抓取一页列表，也可以是合并多个 API 的结果。若进程中断，重新运行同一个脚本即可接着处理未完成的工作。

**0.1 探索版** · [离线增量示例](demo.py) · [Hacker News 示例](hn.py) · [恢复测试](test_flux.py)

## 从源码运行

建议 Python 3.11+、Rust 稳定工具链。离线示例、JavaScript 桥接和完整测试还需要 Node.js 20+。已测试 Windows x64 / Python 3.15 / Node 26 / rustc 1.96。尚未发布到 PyPI。请从仓库根目录运行脚本，或将根目录加入 `PYTHONPATH`。

```powershell
git clone https://github.com/Qujiajun1030/Coursail.git
cd Coursail
python -m pip install -r requirements.txt
python build.py
python demo.py
python demo.py --add
python demo.py --add
python -m unittest -v
```

在全新目录，前三次分别插入 3、1、0 条。demo 使用本地模拟目录，调用真实的 Node 异步函数。`python hn.py` 则会访问 Hacker News 公开 API，读取榜单前 100 个位置及作者，使用 Unix 秒；仅在网络可用且符合数据源使用约定时运行。HTTP 测试使用回环服务器，不依赖公网。

## 写一个可恢复的采集任务

把下面的代码保存到仓库根目录运行。第一次写入三条记录，再次运行时会跳过已有 ID。这个例子不需要联网，也不需要 Node.js。

```python
from coursail import Runtime

with Runtime('sample', version='1', concurrency=4, retries=1) as run:
    rows = run.dataset('rows', key='id', required=['name'])

    @run.worker
    def detail(i):
        rows.put({'id': i, 'name': f'item {i}'})

    def listing(_):
        for i in range(3):
            if not rows.exists(i):
                run.submit(detail, i)

    run.start(listing)

print(run.output, run.report)
```

## 给 Agent 的接口约定

- 一次上下文一个 Run，最多一次 `start(fn, value=None)`，它阻塞到队列排空。入口自动注册，其他工作用 `@run.worker`。函数名唯一；参数使用 JSON 值（对象键为字符串），只接收一个参数，同步执行并返回 None。不要使用 yield / async。仅需要落库时也可以直接 `rows.put`，不调用 start。
- `run.submit(fn, value, key=..., priority=0)` 在当前工作提交后生效。按批次、函数名和 key 去重，省略 key 时取完整输入；高优先级先执行。`run.skip(reason)` 中止并丢弃本工作的暂存内容，记为跳过而非失败。业务计数 `run.inc(name)` 和 `run.event(name, **fields)` 按尝试即时记录，不回滚；勿放入敏感字段。
- `rows.put(dict)` / `rows.extend(records)` 校验主键与必填字段非空值（不接受 None），按键更新，比较规范 JSON 区分新增、更新和不变。`exists` 只查已提交数据，适用于只采新增；若追踪更新，像 hn.py 一样重新获取并写入。并发写同键以最后提交为准。
- `run.cursor('since', default=0)` 读已提交游标，`run.checkpoint('since', next_value)` 写游标。每个游标只用一个顺序写入者。在一个 worker 里写入页面记录、保存下一页游标并提交下一页，三者与完成标记同事务；不要把仅派发了详情任务的列表页当作详情全部完成。大任务按页拆分，工作内部暂存于内存。直接模式每次写入独立提交。
- `run.http.configure(base_url='https://example.org/', timeout=15, retries=2, rate_limit=5)` 在首次请求前调用，速率为每主机每秒请求数。`run.http.get(path, params=..., cache=True)` 返回 requests.Response；可选缓存仅适用于同一身份、同一 URL 的公开数据，运行内共享。默认不跟随跳转。仅支持 GET；按线程复用 Session，不提供跨线程统一登录状态。按来源访问规则设定频率。
- `run.bridge.load('./parser.cjs').normalize(value)`：每次调用新开 Node 子进程，默认 10 秒超时，JSON 传参，支持 Promise，只加载可信本地模块。不是沙箱。

## 断点、增量与结算

从 Flux 原型升级时请重新运行 `python build.py`。旧的 `from flux import Runtime` 仍可用，默认状态目录仍为 `.flux`，无需迁移数据。

当前目录 `.flux/<name>/state.sqlite` 是持久数据源。同名运行互斥。工作失败会重试，耗尽后记录并继续其他工作。默认 `resume=True`：重新执行脚本时优先恢复未结束批次中的未完成和失败工作；已成功结算则新建批次。恢复检查入口、初始参数、处理函数名、字段和 version；业务逻辑变化手动升版本。`resume=False` 放弃未完成批次、保留数据和游标。若要完全隔离，换 `root` 或名称。

工作可能再次执行，框架只对内部 SQLite 提交提供原子性，不对外部副作用承诺恰好一次。每个正常退出的 Run 在 `runs/<id>/` 产出 report.json、events.jsonl 和各数据集的变更 JSONL。硬退出可能没有报告。恢复后的 JSONL 包括整个批次已提交的变化（同键只保留最后一条），报告 data 只统计本次运行，exported 统计导出行数。写入计数不等于覆盖率。检查 status、work.failed、work.skipped 和事件；业务完整性另行验收。历史批次暂不会自动清理。

## 实现边界

Rust `kernel.rs` 负责配额、工作状态转换、重试决策、写入计数与结算，Python 通过 ctypes 调用。线程池、HTTP、SQLite、导出和桥接目前由 Python 适配。还没有 Tokio 原生网络栈、CSS/XPath 封装、完整请求中间件或大规模基准。不是 Scrapy 的兼容实现。
