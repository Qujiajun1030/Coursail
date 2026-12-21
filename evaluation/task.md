# 书店库存 · Bookshop inventory

## 中文任务书

请独立编写一个 Python 3.11+ 单文件采集器。评测方会指定一个技术栈，分别为仅 Python 标准库、标准库加 Coursail 或标准库加 Scrapy。只使用指定的栈。不得查看其他方案、评分代码或答案，不得预填结果或安装依赖。

调用方式为 `python solution.py START_URL OUTPUT_JSON`。仅可向给定的 `http://127.0.0.1:端口` 发送 GET 请求，不得访问其他端口或外部网络。不要启动子进程。脚本应在 30 秒内完成，成功时退出码为 0。

1. 从 `START_URL` 开始，跟随 `a[rel=next]`，直到页面不再提供下一页。忽略无关链接。所有相对链接均以当前页为基准。
2. 每个 `article[data-id]` 代表一本书。读取整数 ID，提取 `h2` 的全部文本，解码 HTML 实体并去掉首尾空白。`a.stock` 指向该书的 JSON 库存。同一 ID 可能跨页重复，内容一致。
3. 抓取每个不同 ID 的库存详情，包括最后会过滤掉的图书。只保留 `offer.stock > 0` 的书，免费但有库存的书必须保留。价格单位为分，不做换算。
4. 将结果写入 `OUTPUT_JSON`，编码 UTF-8。输出单个 JSON 数组，按整数 ID 升序，每本书恰好一行记录，只含整数 `id`、字符串 `title`、整数 `stock` 和整数 `price_cents`。不要将 `offer` 作为嵌套对象输出。
5. 优先确保完全正确并访问所有必需资源。其次避免重复请求，并让代码简洁、可读。不能靠省略缺货商品的请求减少计数。

## English brief

Independently write a single-file Python 3.11+ collector. Your evaluator assigns one stack per attempt. Use the standard library alone, the standard library with Coursail, or the standard library with Scrapy as assigned. Do not inspect other solutions, the evaluator or expected results. Do not hardcode outputs or install dependencies.

The interface is `python solution.py START_URL OUTPUT_JSON`. Only HTTP GET requests to the supplied `127.0.0.1` host and port are allowed. No other ports, external access or subprocesses. Finish within 30 seconds and exit with code 0 on success.

1. Start at `START_URL` and follow `a[rel=next]` until absent. Ignore unrelated links. Resolve relative links against the current page.
2. For each `article[data-id]`, read its integer ID, take the full text of `h2`, decode entities and strip surrounding whitespace. `a.stock` links to the JSON stock offer. Books repeated across pages have identical data.
3. Fetch details for every distinct ID, including books ultimately filtered out. Keep only books with `offer.stock > 0`. Keep free books if available. Preserve prices as integer cents.
4. Write one UTF-8 JSON array to `OUTPUT_JSON`, sorted by ascending numeric ID. Return each qualifying book exactly once with only integer `id`, string `title`, integer `stock` and integer `price_cents`. Flatten the offer.
5. Prioritize correctness and complete source coverage. Then minimize duplicate requests and keep the code concise and readable.

## 格式示例 · Example shapes

```html
<article data-id="27">
  <h2>  Sea <em>&amp; Sky</em> </h2>
  <a class="stock" href="../stock/27.json">Stock</a>
</article>
<a rel="next" href="?page=18">Next</a>
```

```json
{"id":27,"offer":{"stock":2,"price_cents":0}}
```

```json
[{"id":27,"title":"Sea & Sky","stock":2,"price_cents":0}]
```
