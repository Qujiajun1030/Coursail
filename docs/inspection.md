# 快照调试与能力发现

`coursail.inspection` 提供两个可独立使用的工具。`Snapshots` 让 AI 对同一份公开响应反复调试解析代码，`Registry` 用于发现当前程序实际提供的能力。两者均不启动后台服务。

## 录制一次，离线调试多次

以下是独立接口示例。先确认站点允许访问与保存内容。示例不需要登录或 Cookie，关闭重定向。录制默认关闭，必须显式传 `record` 或 `replay`，两种模式互斥。

```python
import requests
from coursail.inspection import Snapshots

url = 'https://hacker-news.firebaseio.com/v0/topstories.json'
with requests.Session() as client:
    client.trust_env = False
    response = client.get(url, timeout=10, allow_redirects=False)
    response.raise_for_status()
    Snapshots(record='fixtures/hn', max_bytes=500_000).save(response)
```

下面的代码不需要联网：

```python
from coursail.inspection import Snapshots, SnapshotMiss

snapshots = Snapshots(replay='fixtures/hn')
try:
    response = snapshots.lookup('https://hacker-news.firebaseio.com/v0/topstories.json')
except SnapshotMiss:
    raise SystemExit('快照不存在，请检查最终请求 URL 和快照目录')
response.raise_for_status()
print(response.json()[:5])
```

- 必须使用 **准备完成的完整 GET URL**，包括查询参数的顺序和编码。URL 只以指纹参与匹配，不会存储原文。同一目录中同 URL 最近一次成功录制会覆盖旧版本。不同语言、格式、请求头可能返回不同内容，应分目录存储，不能依靠请求头匹配。
- `lookup()` 返回 `requests.Response`，重建状态码、URL、编码、解压后的正文和 `Content-Type`、`Content-Language`。不是完整的网络请求回放：不恢复连接、计时、Cookie、请求头、压缩方式或重定向历史。未命中抛 `SnapshotMiss`；快照损坏、被拒绝或超限抛 `SnapshotError`。不回退到网络。接入其他客户端时，在网络调用和缓存前检查 `.replaying` 并直接返回 `lookup` 结果，避免离线漏发请求。
- 每条快照默认限制 **2,000,000 字节正文**，录制与回放均检查。正文以 Base64 存盘而非加密。此上限不限制客户端的网络下载量，也不限制整个目录的总容量。使用可信的本地目录，避免将快照随代码一起提交。
- 只对允许保存的公开 GET 启用。工具拒绝请求体、含用户信息的 URL、常见敏感请求头或查询参数、重定向和标记为 `private` / `no-store` 的响应。**不会自动判断正文是否公开或脱敏**，路径和自定义参数也可能包含敏感信息。不要录制个人数据或任何需要授权的内容。

## 注册并发现能力

```python
import json
from coursail.inspection import Registry

class Cleaner:
    def normalize(self, text, *, lower=False):
        return text.strip().lower() if lower else text.strip()

with Registry() as registry:
    cleaner = registry.register('text.clean', Cleaner(), description='整理文本')
    print(json.dumps(registry.discover(), ensure_ascii=False))
    print(registry.describe('text.clean'))
    assert registry.get('text.clean').normalize(' Tea ') == 'Tea'
```

`register(name, capability, description=..., methods=...)` 返回能力对象，拒绝重复名称。默认读取类的公开方法名、参数名、参数类型位置与是否必填，不输出参数默认值或对象状态。可传方法名列表限制展示，也可传自定义 JSON 元数据字典取代自动描述。`describe(name)` 返回单个描述，`discover()` 返回按注册顺序排列的描述列表；均为独立副本。描述只用于发现，并非权限控制或运行时类型检查。

注册即交给 Registry 管理关闭。`close()` 按注册逆序调用对象的同步 `close()`，相同实例只关闭一次。遇到异常仍尝试关闭其他能力，最后抛 `ExceptionGroup`。可用上下文管理器自动关闭。不要在仍有工作运行时关闭注册表。

在仓库根目录执行 `python -m unittest -v test_inspection`，无需访问外部网络。
