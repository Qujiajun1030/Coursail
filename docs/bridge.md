# Python → Node.js 常驻桥接

只需把本地模块的路径交给 `load`。Python 端同步调用，Node 端可以返回普通值或 Promise。需要 Node.js 20+，不需要额外 npm 依赖。只加载可信模块：它们以当前用户的权限运行，并未隔离在沙箱中。

```python
from coursail.bridge import Bridge

with Bridge() as bridge:
    parser = bridge.load('./parser.cjs', timeout=10)
    assert parser.normalize(1, ' Tea ') == {'id': 1, 'name': 'Tea'}
    records = parser.batch('normalize', [(2, ' Coffee '), (3, ' Milk ')])
    print(bridge.stats)
```

在 Runtime 内直接使用 `run.bridge.load(...)`，由 Runtime 负责关闭。独立使用时建议配合 `with`；`close()` 可重复调用，关闭后的实例不能再次调用。

## 模块与数据

- 一个 Bridge 第一次发起调用时启动一个 Node 子进程。按文件的绝对路径导入，重复加载同一模块会复用模块状态。修改模块代码后需要新建 Bridge。支持 CommonJS、ESM 命名导出与默认对象上的方法。若导出名为 `batch` 或 `call`，请用 `parser.call('batch', ...)` 形式。
- 参数和返回值使用 JSON 数据。对象键为字符串，整数限 JS 安全范围，超大 ID 请转字符串。Python `bytes`、`bytearray`、`memoryview` 转 Node `Buffer`；`Uint8Array` 和 `Buffer` 传回 Python `bytes`。支持嵌套，传输层使用 Base64。请显式转换日期、集合、自定义类；不要返回 undefined、BigInt、NaN 或循环引用。
- `module.batch('fn', [(a, b), (c, d)])` 在一个请求内按序执行 `fn(a, b)` 和 `fn(c, d)`，返回有序列表。每行是位置参数序列。出现异常则停止，`BridgeError.index` 指向首个失败行（从 0 开始）。不会回滚已执行的 JS 副作用。批次整体加载进内存，大数据请分块。
- 并发线程通过请求 ID 匹配结果，异步 JS 可交错运行；同步 CPU 密集工作仍共用一条 Node 事件循环。共享模块内的可变状态需要自行协调。标准输出专用于通信，常规 `console.log` 会重定向到标准错误；请勿直接写文件描述符 1。

## 错误、恢复与统计

- 导出缺失或 JS 抛错：`BridgeError` 提供 `name`、消息 `str(exc)`、`stack` 和 `index`。普通 JS 异常不会回收进程。错误栈可能含本地路径和业务信息，注意脱敏。
- `timeout` 以秒为单位，从请求入队后开始等待，作用于整个调用（含排队、模块加载和整批计算）。超时抛出 `BridgeTimeout`，立即回收该进程，**所有同一进程内尚未完成的其他调用也会失败**。意外退出同样使正在等待的调用失败。下次调用会自动创建新进程并重新导入模块，内存状态丢失；桥接层不自动重放。若外层工作有重试，请保证操作可安全重复。
- `calls` 是 RPC 次数，批量调用算一次；`stats` 返回可 JSON 序列化的快照。`items` 是尝试传入的参数组数，`batches` 是批量请求数，`errors` 包含超时，`timeouts` 是主动超时数。`starts` 含首次启动，`restarts` 不含首次。`inflight` 与 `peak` 为在途及峰值请求数。`duration_ms` 为各次调用耗时之和（并发下可超过墙上时间）；`bytes_sent`、`bytes_received` 为含协议开销的传输字节数。

回归验证：在仓库根目录运行 `python -m unittest -v test_bridge`。
