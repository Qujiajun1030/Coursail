# 从网页到交付文件

`coursail.formats` 的解析和导出可独立于采集任务使用。按需加载第三方依赖：只有 JSON、JSONL、CSV 导出和 `parse.urljoin()` 不需要额外安装格式包。先按仓库首页构建 SDK；在同一 Python 环境下安装所需扩展。

| 能力 | 额外依赖 |
| --- | --- |
| HTML、CSS、XPath、XML | `parsel`（包含 `lxml`） |
| JSONPath | `jsonpath-ng` |
| Excel `.xlsx` | `openpyxl` |
| Parquet | `pyarrow`，建议选有预编译 wheel 的 Python 版本 |

```sh
python -m pip install -r requirements-formats.txt
python -m unittest -v test_formats
```

## 解析、提取与链接补全

```python
from coursail.formats import parse, export_records

doc = parse.html('''
  <base href="../catalog/">
  <article><a href="tea">红<b>茶</b></a></article>
  <article><a href="coffee">咖啡</a></article>
''', base_url='https://example.org/pages/1')

print(doc.css('article a').text())             # 红茶
print(doc.css('article a::attr(href)').getall())  # ['tea', 'coffee']
print(doc.xpath('//article/a/@href').get())   # tea
print(doc.links())                            # ['https://example.org/catalog/tea', ...]

def records():
    for anchor in doc.css('article a[href]'):
        yield {'name': anchor.text(), 'url': anchor.urljoin(anchor.attr('href'))}

print(export_records(records(), 'output/catalog.csv'))  # 2
```

- 在线请求可用 `parse.html(response.text, base_url=response.url)`。文档中的第一个 `<base href>` 优先，与响应地址合并。`doc.links(selector='a[href]', attr='href')` 可改为 `doc.links('img[src]', 'src')`。`parse.urljoin(base, href)` 是独立工具。补全链接不自动下载、不限制协议或域名，继续请求前自行检查授权访问范围。
- 支持链式 `.css()` / `.xpath()`、迭代、下标和切片。在某个节点内用相对 XPath，例如 `.//a`。`.get(default=None)` 取首个匹配（元素返回标记文本），`.getall()` / `.all()` 取全部。`.text(default=None, strip=True)` 取首个元素的全部后代文本；`.attr(name, default=None)` 取首个属性，`.attrs(name)` 跳过缺失属性。空选择器可直接作为假值判断。

```python
from coursail.formats import parse

feed = parse.xml('<feed xmlns="urn:news"><item>今日</item></feed>', namespaces={'n': 'urn:news'})
print(feed.xpath('//n:item/text()').get())  # 今日
print(parse.jsonpath({'items': [{'id': 4}, {'id': 8}]}, '$.items[*].id'))  # [4, 8]
```

XML 严格解析，不加载外部 DTD、不展开实体；含编码声明的 XML 请传原始 `bytes`。JSONPath 使用 `jsonpath_ng.ext` 语法，传字典、列表或 JSON 文本，结果始终是列表，零匹配返回 `[]`。

## 按迭代器导出

```python
from coursail.formats import export_records

def rows():
    for i in range(10_000):
        yield {'id': i, 'name': f'item-{i}'}

export_records(rows(), 'out/items.json')
export_records(rows(), 'out/items.jsonl')
export_records(rows(), 'out/items.csv', columns=['name', 'id'], encoding='utf-8-sig')
export_records(rows(), 'out/items.xlsx', sheet_name='商品')
export_records(rows(), 'out/items.parquet', batch_size=2048, compression='snappy')
```

`export_records(records, path, *, format=None, columns=None, **options)` 接收字符串键的映射迭代器，单次消费，返回记录数（不含表头）。默认按扩展名选择格式，可显式指定 `format='excel'` 或 `format='ndjson'`。自动建父目录，先写同目录临时文件，成功后替换目标文件；不会追加。导出不修改运行报告、工作状态或原始数据。

| 格式 | 约定与选项 |
| --- | --- |
| JSON / JSONL | UTF-8，保留嵌套结构，分别写数组或每行一条。空输入分别得到 `[]` 或空文件。 |
| CSV | 默认 `encoding='utf-8-sig'` 和 `delimiter=','`。默认 `safe_csv=True` 在疑似公式的文本前加单引号；仅需原样交换可信文本时设为 `False`。 |
| Excel | 默认 `sheet_name='Records'`。文本按字符串而非公式写入；16 位以上整数写为文本。超过单表或单元格限制时报错。 |
| Parquet | 默认按 4096 条一批，首批推断类型，后续按同一类型写入。列可能全空、类型变化或含嵌套结构时建议传 `schema=pyarrow.schema(...)`，保持各批结构一致。 |

表格默认从第一条记录取列名；不同记录字段不一致时，用 `columns` 显式声明所有列和顺序。缺失字段补空，未知列报错以免静默漏列。CSV 和 Excel 将嵌套字典、列表写为 JSON 文本。每个文件都要传一个新的迭代器。
