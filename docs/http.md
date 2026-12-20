# HTTP：请求、失败与复用

```python
from coursail import Runtime
import requests

with Runtime('articles', test=True, max_requests=3) as run:
    http = run.http.configure(base_url='https://example.org/', allowed_hosts=['example.org'],
                              connect_timeout=5, timeout=15, retries=1, rate_limit=2)
    try:
        response = http.get('/', params={'page': 1}, cache=True)
        print(response.status_code, response.css('h1').text())
    except requests.Timeout:
        print('请求超时')
    except requests.HTTPError as error:
        print('HTTP 状态码', error.response.status_code)
    except requests.RequestException as error:
        print('请求未完成', type(error).__name__)
```

在首次请求或派生客户端之前调用 `configure`。遵守来源规则与允许的访问频率。响应是 `requests.Response` 的子类，但传输由 Rust 实现，并非完整的 `requests.Session`：不提供 `raw` 流式接口，不接受任意 requests 传输选项。

- 方法：`get`、`head`、`post`、`put`、`patch`、`delete`，或 `request('OPTIONS', url)`。查询参数用 `params=`，请求体可用 `json=`、`data=`、`files=`。`max_bytes` 限制解压后的响应大小，单次只能收紧上限。大文件用 `download(url, path, sha256=...)`，完成后原子替换文件，不同时使用缓存和快照。
- 默认遇到 4xx/5xx 抛出 `requests.HTTPError`，用 `raise_for_status=False` 自行检查。超时、连接失败和被阻止的跳转分别可以用 `requests.Timeout`、`requests.ConnectionError`、`requests.TooManyRedirects` 捕获。这些异常也兼容 `coursail.capabilities.RequestError`，不会再次触发框架级工作重试。参数错误和响应大小超限是 `ValueError`。异常自带的 `request`、`response` 可能含敏感数据，不应直接写日志。
- `timeout` 是单次传输时限（秒），不是整个任务的时限，不包含限速排队或重试退避；`connect_timeout` 约束连接阶段。默认 GET/HEAD 最多额外尝试 2 次，适用于超时、连接失败和 408/429/500/502/503/504。支持 `Retry-After` 秒数和 HTTP 日期，超过 60 秒或格式错误便停止自动重试。其他方法默认不重试，除非单次显式指定 `retries=`，注意外部副作用。默认不跟随跳转；`redirects=2` 允许两次同源 GET/HEAD 跳转。
- `http.client()` 创建独立客户端，`http.session()` 开启独立 Cookie 存储。两者共享运行预算、请求统计和主机限速，继承基础 URL、超时、重试、缓存容量与大小限制；不能放宽父级主机限制。请求头、钩子和 Cookie 不自动继承，按需显式配置。一个会话应只用于同一业务身份。
- `on_request(prepared_request)` 在请求准备后、检查主机和快照前调用，可原地调整请求头，不能改变方法。`on_response(response)` 在拿到最终响应后、自动检查状态码前调用。钩子按逻辑调用触发，命中缓存也调用；不按每次重试或跳转触发。返回值被忽略。查看单次网络尝试用 `http.attempt` 事件。
- `cache=True` 只适合短期、公开、无身份的 GET。缓存属于当前客户端，同键并发调用合并；每次得到独立响应对象。`private`、`no-store`、`no-cache`、`max-age=0`、`Set-Cookie`、`Vary: *`、跳转以及非 2xx 响应不会复用。不实现完整的 HTTP 过期与重新验证策略，需要最新数据时关闭缓存。
- [快照](inspection.md) 只用于公开 GET。录制前会先检查准备好的 URL 和请求头，疑似敏感输入不会发送；响应标记 `private` 或 `no-store` 会拒绝保存。正文不自动脱敏，脱机测试请仅使用可信、获准保存的数据。
