# ⛵ Coursail · 开发手册

[首页](README.md) · **简体中文** · [English](GUIDE.en.md)

**Coursail 是一个以 Rust 为核心、面向 AI Agent 设计的能力导向型数据采集框架。**

> 赋予 AI 能力，而非规定 AI 的工作方式。

用普通 Python 函数决定采什么、怎么采。按需组合 HTTP 请求、并发调度、JavaScript 调用和数据存储等能力。Coursail 保存进度，并报告本次新增、更新了多少条数据，哪些工作仍然失败。

无需继承 Spider，也不用启动后台服务。一个工作可以是抓取一页列表，也可以是合并多个 API 的结果。若进程中断，重新运行同一个脚本即可接着处理未完成的工作。

**0.3** · [离线增量示例](demo.py) · [Hacker News 示例](hn.py) · [Agent 使用说明](skills/coursail/SKILL.md) · [可靠性测试](test_reliability.py)

| 能力 | 从这里开始 |
| --- | --- |
| 结构化网页采集 | [CSS、XPath、XML、JSONPath 和表格导出](docs/formats.md) |
| 进程中断与增量 | [SQLite 原子提交与恢复](docs/storage.md) |
| 多语言 | [常驻 Node.js、批量调用及二进制数据](docs/bridge.md) |
| AI 调试 | [公开响应快照、离线重放和能力注册](docs/inspection.md) |

## 🧭 先选一个入口

| 我想做什么？ | 从哪里开始？ | 能看到什么？ |
| --- | --- | --- |
| 看看增量采集能省多少工作 | [离线商品目录](demo.py) | 三次运行，新增记录和 JS 调用次数从 3 降到 1，再到 0 |
| 用公开 API 采集真实数据 | [Hacker News 榜单](hn.py) | 将排名、文章和作者信息合并成一条记录 |
| 验证断电后能否接着跑 | [强制退出测试](test_flux.py) | 已提交的记录保留，未完成的工作重新执行 |
| 让 AI 编写新脚本 | [复制任务说明](#agent-brief) | 先明确数据字段、唯一键和验收条件，再让 AI 选择实现方式 |

## 🚀 从源码运行

### 1. 安装依赖并构建内核

使用常规 CPython 3.11+。安装 [wheel](https://github.com/Qujiajun1030/Coursail/releases) 无需 Rust，请在**源码目录外**运行。源码构建需要 Rust 稳定工具链、C 编译器、链接器（Windows 推荐 MSVC Build Tools + Windows SDK，Linux 另需 OpenSSL 开发包与 pkg-config）。`demo.py` 的 JavaScript 桥接和完整测试需要 Node.js 20+，`coursail demo` 则不需要。尚未发布到 PyPI。

```powershell
git clone https://github.com/Qujiajun1030/Coursail.git
cd Coursail
python -m pip install -r requirements.txt
python build.py
python -m coursail demo --lang zh
# 可选：启用 Excel / Parquet 并执行完整格式测试
python -m pip install -r requirements-formats.txt
```

### 2. 连续运行三次离线示例

```powershell
python demo.py
python demo.py --add
python demo.py --add
```

示例使用本地商品目录，调用 [真实的 Node.js 异步函数](parser.cjs) 去掉商品名两端的空格。`--add` 在模拟数据源中加入第四件商品，不会清空已有记录。在全新状态目录下，预期结果如下：

| 运行 | 数据源 | 新增 `data.inserted` | 跳过已有 ID | `bridge_calls` |
| --- | ---: | ---: | ---: | ---: |
| 首次运行 | 3 | 3 | 0 | 3 |
| 加入商品 | 4 | 1 | 3 | 1 |
| 原样再跑 | 4 | 0 | 4 | 0 |

第三次没有调用 Node.js，因为列表函数在提交详情工作**之前**就过滤了已有 ID。此时导出的 JSONL 为空，之前的四条记录仍保存在 SQLite 中。

### 3. 验证本地环境或尝试真实数据源

```powershell
# 本地测试，HTTP 用例只访问回环服务器
python -m unittest -v

# 可选：访问 Hacker News 公开 API
python hn.py
```

在线示例读取热门榜单前 100 个位置，按文章 ID 提交详情工作，再查询作者信息。输出包含 `rank`、`title`、`score`、`comments`、`author_karma` 等字段，时间戳单位为秒。已删除、不可用或非文章条目会跳过，因此 **100 个榜单位置不等于 100 条有效记录**。请遵守来源站点的访问约定。

## 🧩 写一个可恢复的采集任务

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

`listing` 负责发现 ID，`detail` 负责构造记录。`run.start` 会等到动态产生的工作都处理完才返回。退出 `with` 后，再读取 `run.report` 和 `run.output`。

## 🔄 断点续采与增量采集

**断点续采**处理的是上次没做完的工作。**增量采集**决定的是新一批工作里哪些数据值得再取一次。

| 目标 | 写法 | 取舍 |
| --- | --- | --- |
| 只发现新记录 | 派发前检查 `rows.exists(id)` | 省去详情请求，但看不到旧记录的修改 |
| 跟踪价格、评分等变化 | 每次重新获取，按相同主键 `rows.put(record)` | 多发请求，未变化的记录不会再次导出 |
| 接着读取有序数据流 | 用 `run.cursor()` 读取进度，`run.checkpoint()` 保存下一个位置 | 数据源必须提供稳定的顺序或游标，每个游标只用一个写入者 |

### 实测一次进程中断

```powershell
python -m unittest -v test_flux.Tests.test_hard_exit
```

这个测试在独立的临时目录中运行。子进程提交第 1 条记录，在处理第 2 条时强制退出。重新启动后，执行顺序是 `1 → 2 → 中断 → 2 → 3`。第 1 条没有重跑，第 2 条重新执行并派发第 3 条。恢复这次运行新增了 **2 条**，整个批次最终导出 **3 条**。

> 只有内部 SQLite 写入、游标、子工作和完成标记能一起提交。外部请求或文件写入可能重复发生，请自行保证重复执行不会产生额外副作用。

<a id="agent-brief"></a>

## 🤖 让 AI 从需求开始

下面这段可以直接交给能读写当前仓库的 AI 编程助手。换成自己的数据源时，尤其要说明是只采新增，还是跟踪已有记录的变化。

```text
请阅读 Coursail 的 README 和 hn.py，用普通 Python 函数编写采集脚本。
目标：采集 Hacker News 热门榜单前 10 个位置的文章。
交付：以 id 为唯一键，保留 rank、title、author、score 和 comments。
更新：每次检查评分与评论数的变化，而不只采新增 ID。
验收：报告新增、更新、未变化、失败和跳过的数量；列出跳过原因。
请给出可重复运行的命令、输出目录和两条样本，不要修改框架源码。
```

### 先试跑，再正式采集

```python
from coursail import Runtime

with Runtime('books', test=True, max_requests=3, progress=lambda s: print(s['queue'])) as run:
    books = run.dataset('books', required=['title'], schema={'id': int, 'title': str},
                        min_records=1, on_invalid='isolate')
    def collect(_):
        doc = run.parse.html('<article><h1>海上航行</h1></article>')
        books.put({'id': 1, 'title': doc.css('h1').text()})
    run.start(collect)
    books.export(run.output / 'all.csv')

print(run.report['quality'], run.output)
```

`test=True` 或 `replay=目录` 将内部状态和输出放入独立的 `trials/<id>`，默认 5 次 SDK 网络请求、20 次记录写入、60 秒协作式时限。超出记录预算会拒绝整个当前工作，不会截断事务。限制不约束第三方库和自定义外部写入，也无法中断卡在任意 Python 代码中的线程。`record=目录` 只应录制允许保存的公开数据，**响应正文不自动脱敏**。回放未命中直接报错，不会回退联网。

### SDK 接口约定

- 一次上下文一个 Run，最多一次 `start(fn, value=None)`，它阻塞到队列排空。入口自动注册，其他工作用 `@run.worker`。函数名唯一；参数使用 JSON 值（对象键为字符串），只接收一个参数，同步执行并返回 None。不要使用 yield / async。仅需要落库时也可以直接 `rows.put`，不调用 start。
- `run.submit(fn, value, key=..., priority=0)` 在当前工作提交后生效。按批次、函数名和 key 去重，省略 key 时取完整输入；高优先级先执行。`run.skip(reason)` 中止并丢弃本工作的暂存内容，记为跳过而非失败。业务计数 `run.inc(name)` 和 `run.event(name, **fields)` 按尝试即时记录，不回滚；勿放入敏感字段。
- `rows.put(dict)` / `rows.extend(records)` 校验主键与必填字段非空值（不接受 None），按键更新，比较规范 JSON 区分新增、更新和不变。`exists` 只查已提交数据，适用于只采新增；若追踪更新，像 hn.py 一样重新获取并写入。并发写同键以最后提交为准。
- `run.cursor('since', default=0)` 读已提交游标，`run.checkpoint('since', next_value)` 写游标。每个游标只用一个顺序写入者。在一个 worker 里写入页面记录、保存下一页游标并提交下一页，三者与完成标记同事务；不要把仅派发了详情任务的列表页当作详情全部完成。大任务按页拆分，工作内部暂存于内存。直接模式每次写入独立提交。
- `run.http.configure(base_url='https://example.org/', allowed_hosts=['example.org'], retries=2, rate_limit=5)` 在首次请求前调用。支持 GET、POST、PUT、PATCH、DELETE，按主机限速，默认仅 GET/HEAD 自动重试。可用 `run.http.session()` 创建独立 Cookie 会话。缓存只用于公开 GET。默认不跟随跳转；`redirects=2` 允许两次同源 GET/HEAD 跳转。`download(url, path, sha256=...)` 分块写临时文件并在校验后替换目标。请根据来源规则设置预算和访问频率。
- `run.bridge.load('./parser.cjs').normalize(value)`：一个 Runtime 复用一个常驻 Node 进程，默认 10 秒超时，支持 Promise、字节和批量调用。仅加载可信模块，不是沙箱。
- `run.parallel.map(fn, inputs)` 按输入顺序产出非持久化结果；`each` 不返回结果。不要在持久化工作内部用它跨线程写入暂存区。持久化工作默认最多暂存 10,000 个动作，超出会拒绝本工作，请按页拆分。
- `run.stats()` 查询当前进度，`run.failures()` 查询失败诊断，`with run.span('parse'):` 关联业务阶段与网络事件。`run.cancel()` 协作停止调度。`run.registry.discover()` 提供当前能力清单。
- `on_invalid='raise'` 默认回滚当前工作，`'isolate'` 将坏行和诊断保存到 `invalid.jsonl`，`'skip'` 只保存诊断。敏感业务应避免将原记录写入隔离文件。`min_records` 检查本批次变更导出条数，不是历史总量；允许零新增时保持默认 0。

## 📊 到哪里看结果？

每次执行结束时，示例都会打印输出目录。以离线商品目录为例：

```text
.flux/catalogue/
├── state.sqlite             # 持久化记录、工作队列和游标
├── lease.sqlite             # 防止同一目录被并发占用
└── runs/<run_id>/
    ├── products.jsonl       # 本批次发生变化的商品，每行一个 JSON 对象
    ├── events.jsonl         # 工作重试、失败、跳过等事件
    ├── report.html          # 双击打开，html='zh' 选中文，html=None 关闭
    └── report.json          # 本次执行的汇总报告
```

| 报告字段 | 如何解读 |
| --- | --- |
| `status` | `succeeded` 正常完成，`partial` 部分成功，`failed` 失败，`cancelled` 已取消。跳过不算失败 |
| `id` / `batch` / `resumed` | 每次运行有独立 ID；从断点恢复时沿用原批次 ID |
| `work` | 工作成功、跳过、失败、重试和峰值并发。列表页本身也算工作，不能当成记录数 |
| `data` | 本次提交的新增、更新、未变化次数 |
| `exported` | 各数据集的批次导出行数，同键只保留最后一条变化 |
| `http` / `bridge_calls` | 框架 HTTP 客户端的请求统计与 Node 调用次数，不含绕过 SDK 的调用 |
| `business` | 脚本通过 `run.inc()` 上报的业务计数，例如 `already_seen` |

**先看失败与跳过，再核对目标范围。** 即使状态为 `succeeded`，也不能仅凭写入条数判断是否漏采。进程被强制终止时可能来不及生成报告，历史批次不会自动清理。

### 恢复与升级

升级前备份 `.flux` 并重新构建或安装。旧的 `from flux import Runtime` 仍可用。首次打开旧数据库会添加诊断列和隔离表。使用变化的入口参数时，建议给 `run.start(..., resume_key='稳定业务标识')` 指定显式身份，同一标识下恢复的是原批次，不能将它复用于不同的查询。

当前目录 `.flux/<name>/state.sqlite` 是持久数据源。同名运行互斥。工作失败会重试，耗尽后记录并继续其他工作。默认 `resume=True`：重新执行脚本时优先恢复未结束批次中的未完成和失败工作；已成功结算则新建批次。恢复检查入口、初始参数、处理函数名、字段和 version；业务逻辑变化手动升版本。`resume=False` 放弃未完成批次、保留数据和游标。若要完全隔离，换 `root` 或名称。

## 🩺 常见问题

| 现象 | 建议先检查 |
| --- | --- |
| 找不到原生动态库 | 在仓库根目录运行 `python build.py`，确认 `rustc --version` 可用，然后重新启动 Python |
| `Node.js is required` | 检查 `node -v`；暂时不需要 JS 时，可先跑上面的纯 Python 业务示例 |
| `database is locked` | 检查同名脚本是否还在运行；需要并行实验时换一个 `root` |
| `Incompatible pending work` | 恢复原脚本和初始输入以继续旧批次；想独立试验则换目录，不必删除数据库 |
| JSONL 为空 | 查看 `data`、`business`、`work.failed` 和事件。可能没有变化，也可能是工作未成功 |

## 🛠️ 当前实现与边界

运行 `python benchmark.py --pages 100 --jobs 10000` 可在本机验证分页、重复链接去重、二次增量和 SQLite 任务提交。测试使用回环 HTTP 服务，不访问外部站点。Windows x64、CPython 3.11 发布包的一次实测：首轮 300 次请求、200 条新增；次轮 100 次列表请求、零详情请求、零新增。独立的 10,000 项无网络写入测试用时 10.375 秒（含队列、事务和导出）。这不是对真实站点的速度预测。

0.3 支持在一台电脑或服务器上并发执行工作，暂不支持多台机器协同处理同一批任务。

[Rust 内核](native/src/lib.rs) 通过 PyO3 提供 Tokio/reqwest 网络传输、批量领取工作、事务写入、并发配额、重试判定与结算。Python 负责业务线程池、数据库初始化与读取、导出和 Node 进程管理。尚未实现 Scrapy API 兼容、分布式调度或任意程序的强隔离；没有对 Scrapy 做吞吐优劣承诺。
