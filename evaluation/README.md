# 离线采集评测 · Offline collector evaluation

同一份[双语任务书](task.md)，三种实现。评测问题是能否从两页 HTML 与五份库存 JSON 正确合并出四本有库存的书，以及每份解法需要多少请求和源码。运行不需要模型、账号或外部站点。

Three implementations share [one task](task.md). Combine two HTML pages with five JSON offers, then check the four in-stock books, request count and source size. No model, account or external site is needed.

## 运行 · Run

在仓库根目录使用 CPython 3.11+。仅标准库方案可直接运行。Coursail 方案需要当前源码的 `Toolkit`、已构建的原生扩展和常规 Python 依赖。Scrapy 可选，本地已用 Scrapy 2.20.0 验证。评测器不会下载依赖。

Use CPython 3.11+ from the repository root. The standard library solution runs without packages. The Coursail solution needs this checkout's `Toolkit`, native extension and Python dependencies. Scrapy is optional. Tested locally with Scrapy 2.20.0. The runner never installs dependencies.

```sh
python evaluation/run.py stdlib
python evaluation/run.py
python evaluation/run.py --seed 91 stdlib coursail
python evaluation/run.py --seed 517 my_stdlib.py my_coursail.py my_scrapy.py
```

| 实现 / Implementation | 方法 / Approach |
| --- | --- |
| [Python 标准库](stdlib_solution.py) | `HTMLParser` + `urllib.request`，按 ID 去重 / deduplicate by ID |
| [Coursail](coursail_solution.py) | `Toolkit` 组合 HTTP、解析和并行映射 / HTTP, parsing and ordered parallel map |
| [Scrapy](scrapy_solution.py) | Spider 回调和请求去重 / callbacks and request deduplication |

## 评分 · Scoring

每个候选脚本在独立临时目录、独立 Python 进程和新回环端口运行，超时 30 秒。同一随机种子生成一致的分页链接、ID 和价格。样本包含跨页重复项、嵌套标题、转义字符、缺货和零价。服务端记录收到的请求。

Each candidate gets a temporary working directory, its own interpreter, a fresh loopback port and 30 seconds. A shared seed generates identical page links, IDs and prices. Cases include duplicate listings, nested markup, escaped characters, zero stock and zero price. The server counts received requests.

| JSON 字段 / Field | 含义 / Interpretation |
| --- | --- |
| `correct_rows`, `expected_rows`, `output_rows` | 内容匹配行数、应有行数、实际行数。重复项不会多得分 / matching, expected and produced rows, without duplicate credit |
| `exact` | 所有字段、类型、数量和排序一致，忽略对象键顺序 / exact values, types, count and order, ignoring object key order |
| `requests`, `distinct`, `unexpected` | 实际请求数、不同请求数、越界请求 / total, distinct and unexpected fixture requests |
| `minimum_requests` | 最少七次，两个列表页加五个详情 / two pages plus five offers |
| `bytes`, `nonblank_lines` | 原始脚本字节及非空行，含注释与导入 / file bytes and nonblank lines including comments and imports |
| `status` | `pass` 要求输出准确、覆盖全部必需资源且没有多余路径。重复请求仅增加计数 / exact output and complete route coverage with no stray routes. Repeats only increase request count |

任何方案失败或全部未测时退出码为 1。缺少 Scrapy 时，内置 Scrapy 方案标为 `untested`，不能当作通过。Exit code 1 means at least one failure or no tested solutions. Missing Scrapy marks its bundled solution `untested`.

## 独立 AI 对照 · Independent AI trials

给每个独立会话只发[任务书](task.md)并指定一种栈。固定模型、上下文预算、文档权限和尝试次数，不展示解法或评分器。保留首次提交及修订稿，使用多个未公开的种子复测。记录模型、版本、尝试次数和实际 token 用量。内置解法仅用于校验评测器，不能代替独立 AI 试验。行数不代表开发耗时、上手难度或框架优劣。

Give fresh sessions only [the task](task.md) and one assigned stack. Keep the model, context budget, documentation access and attempts constant. Hide reference solutions and the grader. Save first drafts and revisions, test multiple unseen seeds and record model, versions, attempts and actual token usage separately. Bundled solutions are checks for the grader. Their line counts cannot establish development speed, ease of use or framework superiority.

**信任边界 · Trust boundary**　仅运行审核过的脚本。子进程移除代理变量并限制常见 Python 套接字操作，原生网络调用不受 Python 审计钩子约束。执行未知代码需要额外的操作系统隔离和外网禁用。Run reviewed code only. The worker clears proxy settings and restricts common Python socket calls. Native transports can bypass Python audit hooks. Use an OS sandbox with external networking disabled for untrusted candidates.
