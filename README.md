<p align="center"><img src="docs/assets/hero.svg" width="100%" alt="Coursail — Data collection that picks up where you left off."></p>

<p align="center"><strong>简体中文</strong> · <a href="README.en.md">English</a> · <a href="https://github.com/Qujiajun1030/Coursail/releases">下载安装包</a> · <a href="GUIDE.md">开发手册</a> · <a href="skills/coursail/SKILL.md">Agent Skill</a></p>

# ⛵ 采到一半断了？重跑脚本，从没做完的地方继续。

Coursail 是一个嵌入 Python 的数据采集运行时。用普通函数写采集逻辑，Rust 内核负责网络传输、领取任务和事务写入。**不用继承 Spider，不用启动服务，也不需要大模型 API Key。**

假如 100 篇文章中只有 3 篇获取失败，重跑同一脚本时，只需处理那 3 篇。批次结束后，再次执行就可以跟踪内容变化。

## 🚀 先试一次断点续采

使用常规 CPython 3.11+，在**源码仓库之外**打开终端。复制对应系统的安装命令，不需要 Rust 或 Node.js。

**Windows x64**

```sh
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.3.1/coursail-0.3.1-cp311-abi3-win_amd64.whl"
```

<details><summary><b>Linux x64（glibc 2.28+）和 macOS 11+（Apple Silicon）</b></summary>

```sh
# Linux x64
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.3.1/coursail-0.3.1-cp311-abi3-manylinux_2_28_x86_64.whl"

# macOS arm64
python -m pip install "https://github.com/Qujiajun1030/Coursail/releases/download/v0.3.1/coursail-0.3.1-cp311-abi3-macosx_11_0_arm64.whl"
```

</details>

**运行离线演示**

```sh
python -m coursail demo --lang zh
```

[下载文件与 SHA256](https://github.com/Qujiajun1030/Coursail/releases/tag/v0.3.1) · [其他平台从源码构建](GUIDE.md)。尚未发布到 PyPI。所有 `coursail` 命令都可以改用 `python -m coursail`。

```text
Coursail  /  离线书店
01  首采    2 条已保存，1 条模拟超时
02  续采    只重跑失败的 1 条，本批共 3 条
03  更新    1 条新增，1 条修改，2 条未变
```

演示不联网。第一次超时是故意安排的，队列、SQLite 提交和恢复都是真实的。每次演示会新建一个目录，里面有 **4 本书的完整 CSV** 和一份可直接打开的 **HTML 报告**。

<p align="center"><img src="docs/assets/report-zh.png" width="680" alt="真实离线报告：第一次部分成功，第二次只补采失败项，第三次识别价格变化和新书"></p>

## 🛠️ 从可编辑的项目开始

```sh
coursail init my-books
python my-books/collect.py
```

打开 `my-books/books.html`，把价格 **18 改成 19**，再运行一次。你会看到 `updated: 1`、`unchanged: 2`。接下来，把[示例脚本](coursail/starter.py)的本地输入换成允许采集的网页即可。已有目录不会被覆盖。

只想嵌入已有脚本？下面的例子可直接离线运行：

```python
from coursail import Runtime

with Runtime('library', html='zh') as run:
    books = run.dataset('books', required=['title'])

    @run.worker
    def detail(book_id):
        books.put({'id': book_id, 'title': f'航海日志 {book_id}'})

    def listing(_):
        for book_id in books.missing([1, 2, 3]):
            run.submit(detail, book_id)

    run.start(listing)
    books.export(run.output / 'all.csv')

print(run.report['status'], run.output / 'report.html')
```

`missing()` 适合只采新 ID。想跟踪价格变化，就重新获取已知记录，按原主键写入。**自动 JSONL 是本批次的变更，`export()` 才是完整数据集。**

## 🧭 选择适合的工具

| 你现在的需求 | 建议 |
| --- | --- |
| 发一次请求，读取一段 JSON | Requests 就够了 |
| 已有成熟的 Spider、Pipeline 或中间件 | 继续使用 Scrapy；Coursail 不兼容其 API |
| 给普通 Python 脚本加上持久化并发、续采和变更交付 | 用 Coursail 的 `Runtime`、`worker` 和 `dataset` |
| 让 AI 编写并验收脚本 | 提供 [Skill](skills/coursail/SKILL.md)，配合试运行、快照和 JSON 诊断 |

### 常用入口

| 想做什么 | 去哪里看 |
| --- | --- |
| 用公开 API 合并榜单、文章和作者 | [Hacker News 实例](hn.py) · [HTTP、限速、重试](docs/http.md) |
| 解析网页或交付表格 | [CSS、XPath、JSONPath、CSV、Excel、Parquet](docs/formats.md) |
| 从 Python 复用本地 JS | [常驻 Node 进程](docs/bridge.md) · [离线商品示例](demo.py) |
| 弄清中断时会保留什么 | [事务边界](docs/storage.md) · [强制退出测试](test_flux.py) |
| 查看环境或重建历史报告 | `coursail doctor` · `coursail report 运行目录1 运行目录2 --lang zh -o history.html` |
| 用相同样本反复调试 | [录制、离线回放与能力注册](docs/inspection.md) · [本地基准](benchmark.py) |

## 🤖 给你的 AI 编程助手

> 阅读 Coursail 的 Skill，先运行 `coursail describe`。用 `coursail init` 创建示例，先拿本地样本验证。再为我指定的公开来源编写脚本：按 ID 去重，跟踪价格变化，使用 `test=True` 限制试运行。交付完整 CSV、HTML 报告和复跑命令。分别说明失败、跳过和未覆盖的范围。

`test=True` 隔离内部数据库，默认限制 5 次 SDK 网络请求、20 次记录写入和 60 秒协作时间。**这不是沙箱**。外部调用可能重复执行；快照正文不会自动脱敏。仅处理有权访问、保存的数据，遵守来源规则和速率限制。

## 🌊 一起改进 Coursail

目前专注单机运行，不做分布式调度。如果它帮你省掉了一次从头重跑，欢迎点个 ⭐，或[告诉我们哪里还不顺手](https://github.com/Qujiajun1030/Coursail/issues/new/choose)。

[贡献指南](CONTRIBUTING.md) · [版本与路线图](ROADMAP.md) · [构建状态](https://github.com/Qujiajun1030/Coursail/actions/workflows/ci.yml) · [发布流程](docs/releasing.md)
