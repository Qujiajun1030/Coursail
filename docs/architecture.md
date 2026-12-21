# 从一项能力开始 · Composing Coursail

[中文首页](../README.md) · [English](../README.en.md) · [离线对照任务 / Evaluation](../evaluation/README.md)

业务代码决定执行顺序、数据结构和失败处理。可以保留原有客户端，只引入解析器，也可以把普通函数交给有界线程池。持久化是单独的选择。

Your code controls sequencing, data structures and error handling. Keep your existing client, add a parser, or run ordinary functions in a bounded thread pool. Persistence is optional.

| 需要 / Need | Python API | 边界 / Boundary |
| --- | --- | --- |
| HTML / XML / JSONPath | `parse` | 不加载原生扩展 / No native extension import |
| 写文件 / Write files | `export_records(rows, path)` | 只写指定输出 / Explicit output only |
| 网络 / HTTP | `with Http(...) as http` | 首次传输时创建客户端 / Lazy native transport |
| 并发 / Parallelism | `Parallel(4).map(fn, items)` | 有序迭代，每次 map 最多四项在途 / Ordered iterator, per-map bound |
| 可信 JS / Trusted JS | `with Bridge() as js` | 调用时启动 Node / Starts Node on use |
| 组合 / Composition | `with Toolkit() as kit` | 管理资源，不自动写运行文件 / Resource ownership without automatic run files |
| 持久化 / Durable work | `with Runtime('books') as run` | SQLite、队列、数据集和报告 / SQLite, queue, datasets and reports |

## 示例 · Use existing Python objects

```python
from coursail import Toolkit

pages = {'en': '<h1>Sea</h1>', 'zh': '<h1>海</h1>'}
with Toolkit(concurrency=2, max_requests=0) as kit:
    def extract(pair):
        language, html = pair
        return {'lang': language, 'title': kit.parse.html(html).css('h1').text()}

    rows = kit.parallel.map(extract, pages.items())
    assert kit.export_records(rows, 'titles.csv') == 2
```

`map` 按需消费输入，异常在读取对应结果时传播。应在上下文内消费迭代器。`max_requests` 仅约束通过该 HTTP 客户端及其子客户端发送的网络尝试。自定义函数可以使用其他库，外部副作用由调用者负责。

Consume the iterator inside the context. Exceptions propagate when reading a result. The request budget applies to attempts by the shared HTTP client family. It cannot restrict other libraries or undo external effects.

## 0.4 架构审计 · Architecture review

| 原有问题 / Finding | 改动及验证 / Change and evidence |
| --- | --- |
| 原有公共入口鼓励所有脚本进入持久化生命周期 / Public entry points emphasized durable work | [直接导入](../coursail/__init__.py) 与 [Toolkit](../coursail/toolkit.py) 共用原有实现。[测试](../test_toolkit.py)在空目录验证零自动文件、按需导入和有界输入。 |
| Rust 逻辑依赖 Python 类型 / Core logic coupled to PyO3 | [core](../core/src/lib.rs) exposes transport, controller and transactional storage using Rust types. [native](../native/src/lib.rs) converts types, maps errors and releases the GIL during blocking work. |
| Agent 需要遍历完整描述 / Discovery required the full contract | `coursail describe --list` returns a compact index. `coursail describe parse` adds return types and selection methods. `coursail describe` keeps the earlier registry format. |
| 复用边界仍不完整 / Remaining coupling | Python still initializes the database schema, executes callbacks, prepares HTTP requests, handles retries, parses documents, exports records and manages Node. Rust Store expects the SDK schema. Node is a bridge to trusted modules, not an independent SDK. |

独立验证 Rust 层，无需 Python。Test the core independently with a Rust toolchain, C compiler and native TLS development libraries.

```sh
cargo test --locked -p coursail-core
cargo tree --locked -p coursail-core
```

Rust users can depend on `coursail-core` via a local path to `core/`. The API is experimental. The synchronous transport owns its runtime. From async code call it on a blocking thread. The transport handles a single request. Host policies, caching and request budgets belong to the Python SDK.

```rust
use coursail_core::network::{Request, Transport};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let http = Transport::new(3.0, 5.0, false, None)?;
    let page = http.request(Request::get("https://example.org/"))?;
    println!("{} {}", page.status, page.size);
    Ok(())
}
```

## 验收 · Evidence

Windows x64、CPython 3.11、Scrapy 2.20.0，随机种子 42、91、517。三份[参考实现](../evaluation/README.md)每次均取得 4 条正确记录，7 次请求。源码非空行分别为标准库 46、Coursail 20、Scrapy 30。样本规模很小，不能从行数推断开发效率。

In a separate exploratory trial, fresh agents saw the same task and could consult public API help twice. With seed 873, the first standard-library attempt misused HTTPConnection as a context manager. Scrapy and Coursail returned all four rows in seven requests. The first Coursail attempt still wrote a custom HTML parser. After adding Selection methods to discovery, a fresh attempt used the built-in parser and passed. This small observation guided documentation changes. It does not establish causality or relative model performance.
