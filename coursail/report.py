"""Single-file offline summaries. The input order is the run chronology."""
from html import escape
from pathlib import Path
import re


_STYLE = '''
*{box-sizing:border-box}body{margin:0;color:#14384b;background:#eff5f5;font:15px/1.55 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}main{max-width:1080px;margin:36px auto;padding:0 24px}header{position:relative;isolation:isolate;background:linear-gradient(117deg,#06273e,#10546a);border-radius:22px;overflow:hidden;color:white;padding:32px 36px 72px}header svg{position:absolute;right:0;bottom:0;height:100%;z-index:-1}header p{color:#bce4e9;margin:8px 0}h1,h2,h3,p{margin:0}h1{font-size:clamp(28px,4vw,44px);letter-spacing:-.035em;line-height:1.2;margin-top:18px}small,footer,.hint{color:#536e7b;font-size:13px}.brand{font-weight:750;letter-spacing:.17em;font-size:12px;color:#92ede2}.metrics{display:grid;grid-template-columns:repeat(4,1fr);position:relative;margin:-46px 22px 30px;background:white;box-shadow:0 9px 24px #173c5110;border-radius:15px;padding:19px 0}.metrics div{padding:0 24px;border-left:1px solid #dee9ed}.metrics div:first-child{border:0}.metrics b{display:block;font-size:clamp(22px,3vw,32px);line-height:1.25}.metrics div:first-child b{color:#007b73}h2{font-size:21px}.section{display:flex;align-items:baseline;justify-content:space-between;flex-wrap:wrap;gap:6px;margin-bottom:16px}.timeline{padding-left:35px;position:relative}.timeline:before{content:'';position:absolute;left:9px;top:30px;bottom:30px;border-left:2px dashed #a5c8cd}article{position:relative;background:white;border:1px solid #dae6e8;border-radius:17px;margin-bottom:18px;padding:22px 26px;overflow-wrap:anywhere;break-inside:avoid}article:before{content:'';position:absolute;top:28px;left:-35px;width:12px;height:12px;border-radius:50%;background:var(--tone);border:3px solid white;box-shadow:0 0 0 2px #c7dadd}.good{--tone:#00766d;--tint:#e2f6f1}.warn{--tone:#92500b;--tint:#fff1d6}.bad{--tone:#ad3340;--tint:#ffecef}.neutral{--tone:#506580;--tint:#edf1fa}.row,h3,.actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px 14px}h3{font-size:19px}.row{justify-content:space-between}.pill{display:inline-block;padding:4px 11px;color:var(--tone);background:var(--tint);font-size:13px;font-weight:700;border-radius:20px}.route{color:#246174;font-size:14px;font-weight:600}.actions{margin:15px 0 9px;color:#456171;font-size:14px}.actions b{color:#14384b}.dot{display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:6px}.bar{display:flex;height:8px;overflow:hidden;border-radius:5px;background:#e2ebef}.facts{display:flex;flex-wrap:wrap;gap:5px 18px;font-size:13px;color:#496470;margin:12px 0}.quality{display:flex;align-items:center;gap:8px 14px;flex-wrap:wrap;border-top:1px solid #e4edef;padding-top:12px;margin-top:12px;font-size:14px}.note{background:#fff6e6;border-left:3px solid #e5a344;margin-top:12px;padding:12px 16px;border-radius:3px 10px 10px 3px;color:#6a4520;font-size:14px}.note p{margin-top:4px}code{font:13px/1.6 ui-monospace,Consolas,monospace}footer{padding:6px 0 18px 35px}footer p+p{margin-top:6px}strong{color:#154f61}
@media(max-width:690px){main{padding:0 12px;margin:12px auto}header{padding:24px 18px 62px}header svg{opacity:.32;right:-90px}.metrics{grid-template-columns:1fr 1fr;margin:-40px 10px 22px;gap:14px 0;padding:15px 0}.metrics div{padding:0 14px}.metrics div:nth-child(3){border:0}.timeline{padding-left:21px}.timeline:before{left:5px}article{padding:16px}article:before{left:-22px;width:8px;height:8px}.section{display:block}footer{padding-left:0}.actions{gap:5px 10px}}
@media print{body{background:white}main{margin:0;padding:0}header,.pill,.bar,.dot{print-color-adjust:exact}header{background:#123f54}.metrics{box-shadow:none;border:1px solid #d8e4ea}}
'''

_SAIL = '''<svg viewBox="0 0 500 250" aria-hidden="true" fill="none">
<g stroke="#99ecdc" opacity=".16"><circle cx="327" cy="132" r="102"/><circle cx="327" cy="132" r="146"/><circle cx="327" cy="132" r="197"/><path d="M327 0V250M100 132H500" stroke-dasharray="4 7"/></g>
<circle cx="405" cy="70" r="23" fill="#ffcb80"/><path d="M26 163Q105 20 209 93T465 53" stroke="#78e0ce" stroke-dasharray="4 7"/><circle cx="209" cy="93" r="4" fill="#92ede2"/>
<path d="M216 157L416 157Q395 192 354 194H275Q243 190 216 157" fill="#8ae2d6"/><path d="M323 30V148H233Q280 110 323 30" fill="#f6ffff"/><path d="M332 56V148H401Q351 116 332 56" fill="#93e9de"/><path d="M323 26L289 36L323 42Z" fill="#ffcb80"/>
<path d="M0 193Q76 154 192 184T390 177T510 187V260H0Z" fill="#137987"/><path d="M0 200Q84 160 214 195T438 195T520 204V254H0Z" fill="#0a485f"/><path d="M150 192Q270 235 409 201T530 207" stroke="#76dcce" stroke-width="2"/></svg>'''


def _obj(value):
    return value if isinstance(value, dict) else {}


def _n(value):
    return value if type(value) is int and 0 <= value < 2**64 else 0


def _label(value, fallback=''):
    # Only SDK identifiers, never arbitrary prose, URLs, paths, tracebacks or payloads.
    if isinstance(value, str) and re.fullmatch(r'[\w-]{1,80}', value):
        return escape(value, quote=True)
    return fallback


def _duration(ms):
    if ms < 1000:
        return f'{ms} ms'
    if ms < 60000:
        return f'{ms / 1000:.2f} s'
    return f'{ms // 60000}:{ms // 1000 % 60:02d} min'


def _diagnosis(info, t):
    loc = _obj(info.get('location'))
    kind = _label(info.get('error'), t('Work failure', '工作失败'))
    handler = _label(info.get('handler')) or _label(loc.get('function'))
    filename = loc.get('file')
    source = ''
    if isinstance(filename, str):
        leaf = re.split(r'[/\\]', filename)[-1]
        if re.fullmatch(r'[\w-]{1,80}\.py', leaf):
            source = escape(leaf)
    line = _n(loc.get('line'))
    if line:
        source += f':{line}' if source else t(f'Line {line}', f'第 {line} 行')
    field = _label(info.get('field'))
    if field:
        field = t('Field: ', '字段：') + field
    where = ' · '.join(filter(None, (handler, source, field)))
    if kind == 'InvalidRecord' or info.get('code') == 'INVALID_RECORD':
        advice = t('Check the selector, required fields and schema before resuming.', '核对选择器、必填字段和类型，再恢复批次。')
    elif kind in ('RequestError', 'ConnectionError', 'TimeoutError'):
        advice = t('Check source availability, request limits and timeouts.', '检查数据源可用性、请求配额和超时设置。')
    elif kind == 'SnapshotMiss':
        advice = t('Check the recorded URL and query parameters.', '检查已录制的地址和查询参数。')
    else:
        advice = t('Inspect the failing operation and its input locally.', '在本地检查失败操作及其输入。')
    return f'<div class="note"><b>{kind}</b>　<code>{where}</code><p>{advice}</p></div>'


def _render(runs, zh):
    def t(en, cn):
        return cn if zh else en

    states = {'succeeded': ('good', t('Succeeded', '成功')), 'partial': ('warn', t('Partial', '部分成功')),
              'failed': ('bad', t('Failed', '失败')), 'cancelled': ('neutral', t('Cancelled', '已取消'))}
    keys = [('inserted', t('Inserted', '新增'), '#09867c'), ('updated', t('Updated', '更新'), '#3974bc'),
            ('unchanged', t('Unchanged', '未变化'), '#adc3ce'), ('invalid', t('Invalid', '无效'), '#e59345')]
    runs = [_obj(r) for r in runs]
    cards = []
    batches = {}
    previous = {}
    for i, run in enumerate(runs, 1):
        status = run.get('status')
        tone, state = states.get(status if isinstance(status, str) else '', ('neutral', t('Unknown', '未知')))
        batch = run.get('batch')
        resumed = run.get('resumed') is True
        if isinstance(batch, str) and batch:
            number = batches.setdefault(batch, len(batches) + 1)
            route = t(f'Batch {number:02}', f'批次 {number:02}')
            if resumed:
                earlier = previous.get(batch)
                route += ' · ' + (t(f'Resumed from run {earlier:02}', f'续采自第 {earlier:02} 次运行') if earlier else t('Resumed', '续采'))
            previous[batch] = i
        else:
            route = t('Resumed', '续采') if resumed else t('Standalone', '独立运行')
        if run.get('trial') is True:
            route += ' · ' + t('Trial', '试运行')
        ms = _duration(_n(run.get('duration_ms')))
        title = t(f'Run {i:02}', f'第 {i:02} 次运行')
        card = [f'<article class="{tone}"><div class="row"><h3>{title}<span class="pill">{state}</span></h3>',
                f'<span class="route">{route}　/　{ms}</span></div><div class="actions">']
        data = _obj(run.get('data'))
        bar = []
        for key, label, color in keys:
            count = _n(data.get(key))
            card.append(f'<span><i class="dot" style="background:{color}"></i>{label} <b>{count:,}</b></span>')
            if count:
                bar.append(f'<i style="background:{color};flex:{count}"></i>')
        card.extend(['</div><div class="bar" aria-hidden="true">', *bar, '</div><div class="facts">'])
        work = _obj(run.get('work'))
        facts = [(t('Work completed', '工作成功'), work.get('succeeded')), (t('Failed', '失败'), work.get('failed')),
                 (t('Retried', '重试'), work.get('retried')), (t('Skipped', '跳过'), work.get('skipped')),
                 ('HTTP', _obj(run.get('http')).get('requests')), (t('JS calls', 'JS 调用'), run.get('bridge_calls'))]
        card.extend(f'<span>{name} <b>{_n(n):,}</b></span>' for name, n in facts)
        card.append('</div>')
        quality = _obj(run.get('quality'))
        exports = _obj(run.get('exported'))
        for name in dict.fromkeys([*quality, *exports]):
            check = _obj(quality.get(name))
            passed = check.get('passed')
            label = _label(name, t('Dataset', '数据集'))
            actual = _n(exports.get(name, check.get('actual')))
            minimum = _n(check.get('minimum'))
            caption = t('Batch export', '批次导出') if batch else t('Export', '导出')
            card.append(f'<div class="quality"><strong>{label}</strong><span>{caption} <b>{actual:,}</b></span>')
            if type(passed) is bool:
                flag, text = ('good', t('Passed', '通过')) if passed else ('bad', t('Below minimum', '未达标'))
                card.append(f'<span>{t("Minimum", "最低要求")} {minimum:,}</span><span class="pill {flag}">{text}</span>')
            card.append('</div>')
        failures = run.get('failures')
        issues = [_obj(run.get('error'))] + (failures if isinstance(failures, list) else [])
        issues = [d for d in issues if _obj(d)]
        card.extend(_diagnosis(d, t) for d in issues[:5])
        if len(issues) > 5:
            card.append('<p class="hint">' + t('Showing the first five diagnostics.', '仅显示前五条诊断。') + '</p>')
        card.append('</article>')
        cards.append(''.join(card))
    total_ms = _duration(sum(_n(r.get('duration_ms')) for r in runs))
    metrics = [(label, f'{sum(_n(_obj(r.get("data")).get(k)) for r in runs):,}') for k,label,_ in keys[:3]]
    metrics.append((t('Total duration', '累计耗时'), total_ms))
    summary = ''.join(f'<div><small>{label}</small><b>{value}</b></div>' for label,value in metrics)
    title = t('Collection report', '采集报告')
    counts = t(f'Runs: {len(runs)}　/　Batches: {len(batches)}', f'{len(runs)} 次运行　/　{len(batches)} 个批次')
    timeline = ''.join(cards) or f'<p>{t("No runs to display.", "暂无运行记录。")}</p>'
    return f'''<!doctype html>
<html lang="{'zh-CN' if zh else 'en'}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Coursail · {title}</title><style>{_STYLE}</style></head><body><main>
<header>{_SAIL}<div class="brand">COURSAIL　/　{t('VOYAGE LOG', '航行日志')}</div><h1>{title}</h1><p>{counts}</p></header>
<div class="metrics">{summary}</div><div class="section"><h2>{t('Run history', '运行时间线')}</h2><span class="hint">{t('Oldest to newest', '按执行顺序排列')}</span></div>
<section class="timeline">{timeline}</section>
<footer><p>{t('Totals count write operations, not unique records. Resumed exports include earlier changes in the same batch. Do not add them together.', '汇总按写入次数统计，不代表唯一记录数。续采导出已包含同批次此前的变更，请勿重复累加。')}</p>
<p>{t('Offline report · Record contents, raw errors and request URLs are omitted.', '离线报告 · 不含记录正文、原始错误消息和请求地址。')}</p></footer></main></body></html>'''


def write_report(path, runs, *, language='en'):
    """Write UTF-8 HTML from chronological Runtime reports and return its path.

    Dataset and handler identifiers, field names and Python basenames are visible.
    Keep sensitive values out of these identifiers when distributing reports.
    """
    if language not in ('en', 'zh', 'zh-CN'):
        raise ValueError('language must be en or zh')
    page = _render(runs, language != 'en')
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(page, encoding='utf-8')
    return target
