<p align="center"><img src="docs/assets/hero.svg" width="100%" alt="Coursail — Data collection tools for AI agents and Python."></p>

<p align="center"><strong>简体中文</strong> · <a href="README.en.md">English</a> · <a href="GUIDE.md">开发手册</a> · <a href="skills/coursail/SKILL.md">Agent Skill</a> · <a href="docs/architecture.md">架构</a> · <a href="evaluation/README.md">评测</a></p>

# ⛵ 给 AI Agent 自由组合的数据采集工具

**Coursail 提供采集能力，你和 AI 用普通 Python 决定怎么组织代码。** 解析一段 HTML 可以只导入一个函数。处理一批页面时可以组合并发、HTTP 和 JavaScript。需要保存任务进度时，再启用 `Runtime`。

Rust 核心负责网络传输、工作领取与事务写入。Python 函数、循环和第三方库可以照常使用。无需继承 Spider、启动后台服务或配置大模型密钥。

## 🚀 安装 0.4.0

使用标准 CPython 3.11+，在源码目录外选择一条命令。以下示例均可离线运行，安装预编译包无需 Rust。只有调用本地 JavaScript 时才需要 Node.js。

**Windows x64**

```sh
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.4.0/coursail-0.4.0-cp311-abi3-win_amd64.whl"
```

**Linux x64 · glibc 2.28+**

```sh
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.4.0/coursail-0.4.0-cp311-abi3-manylinux_2_28_x86_64.whl"
```

**macOS 11+ · Apple Silicon**

```sh
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.4.0/coursail-0.4.0-cp311-abi3-macosx_11_0_arm64.whl"
```

[发布文件与校验值](https://github.com/Qujiajun1030/Coursail/releases/tag/v0.4.0) · [从源码构建](GUIDE.md) · `coursail doctor` 检查环境。命令行入口也可写成 `python -m coursail`。

## 🧩 按需选择能力

### 直接解析和导出

把下面的代码放进已有脚本，就能将两本书的标题写入 CSV。`parse` 和 `export_records` 都可单独导入。

```python
from coursail import parse, export_records

doc = parse.html('<h2>海图</h2><h2>航海日志</h2>')
rows = [{'title': node.text()} for node in doc.css('h2')]
export_records(rows, 'titles.csv')
print(rows)
```

### 用 Toolkit 组合并发、解析和网络

```python
from coursail import Toolkit

pages = ['<h1>海图</h1>', '<h1>潮汐表</h1>', '<h1>航海日志</h1>']

with Toolkit(concurrency=3, max_requests=7) as kit:
    def title(html):
        return kit.parse.html(html).css('h1').text()

    print(list(kit.parallel.map(title, pages)))
```

`kit.parallel.map` 最多并发执行 3 个函数，按输入顺序返回结果。`max_requests=7` 限制 SDK 的网络请求次数，上例消耗 0 次。`Toolkit` 不打开数据库，也不创建运行目录。

- **接入网页**　把输入换成允许访问的 URL，在函数中用 `kit.http.get(url).text` 读取网页。参见 [HTTP 配置与速率限制](docs/http.md)。
- **复用已有 JS**　用 `kit.bridge.load('./parser.cjs').normalize(1, ' Sea ')` 调用可信本地模块。参见 [Node.js 桥接](docs/bridge.md)。
- **交付表格**　可选用 JSON、JSONL、CSV、Excel 或 Parquet。参见 [解析与导出](docs/formats.md)。

## 🤖 让 AI 自己选择工具

```sh
coursail describe --list
coursail describe parse
```

第一条命令列出可用能力，第二条只查看解析接口。将 [Agent Skill](skills/coursail/SKILL.md) 和下面的需求交给编程助手即可。

> 从我提供的 HTML 样本中提取书名与价格，导出 CSV。用 Coursail 查询所需接口，自己选择 Python 写法。先离线检查空标题、缺失价格和重复记录。交付可运行脚本、样例输出和验证命令，说明还有哪些情况没验证。

[查看评测任务与验证方法](evaluation/README.md) · [了解 Rust 与 Python 的职责分工](docs/architecture.md)

## ⚓ 需要断点续采时，再用 Runtime

`Runtime` 提供相同的工具，另加持久化队列、数据集和运行报告。下面的例子第一次写入三条记录，第二次跳过已保存的 ID。

```python
from coursail import Runtime

with Runtime('library', html='zh') as run:
    books = run.dataset('books', required=['title'])

    @run.worker
    def detail(i):
        books.put({'id': i, 'title': f'航海日志 {i}'})

    def listing(_):
        for i in books.missing([1, 2, 3]):
            run.submit(detail, i)

    run.start(listing)
    books.export(run.output / 'all.csv')

print(run.report['status'], run.output / 'report.html')
```

要跟踪价格变化，请重新获取已知记录并按原主键写入。**自动 JSONL 保存批次变更，`books.export()` 导出完整数据集。** 同一工作中的内部写入、子任务和游标一起提交，外部操作可能重复。详见 [事务与恢复边界](docs/storage.md)。

### 看一次真实的中断恢复

```sh
coursail demo --lang zh
```

离线书店先保存两本书，模拟一次超时，第二轮只补采失败的那一本。第三轮识别一本新增、一本修改和两本未变。打开输出目录中的完整 CSV 和 HTML 报告即可核对。

<details><summary>查看报告与可编辑示例</summary>

<p align="center"><img src="docs/assets/report-zh.png" width="680" alt="离线书店的三轮运行报告"></p>

```sh
coursail init my-books
python my-books/collect.py
```

将 `my-books/books.html` 中的价格从 18 改成 19，重新运行脚本，检查 `updated: 1` 和 `unchanged: 2`。

</details>

## 🧭 深入使用

[公开 API 示例](hn.py) · [录制和离线回放](docs/inspection.md) · [进程强制退出测试](test_flux.py) · [本地基准](benchmark.py) · [贡献指南](CONTRIBUTING.md) · [路线图](ROADMAP.md)

Coursail 当前面向单机任务。只采集有权访问和保存的数据，遵守来源规则及速率限制。`test=True` 隔离 Runtime 内部状态，无法约束外部程序。保存快照前请检查正文中的敏感信息。
