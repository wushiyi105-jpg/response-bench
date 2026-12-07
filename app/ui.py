from __future__ import annotations

import html
import json
from typing import Any

from . import domain

NAV = [
    ("/app", "工作台"),
    ("/app/evals", "盲评"),
    ("/app/evals/new", "新建"),
    ("/app/ai", "AI 记录"),
    ("/app/settings/ai", "模型设置"),
    ("/help", "帮助"),
]

STATUS_CLASS = {
    "awaiting_scores": "warn",
    "scored": "ok",
    "approved": "ok",
    "archived": "muted",
    "pending": "warn",
    "running": "warn",
    "completed": "ok",
    "failed": "warn",
    "cancelled": "muted",
    "stale": "warn",
}

CAP_LABELS = {"score": "模型评分", "judge": "判断", "explain": "解释", "generate": "生成", "observe": "观察"}


def e(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def _json(value: Any) -> str:
    return e(json.dumps(value, ensure_ascii=False, indent=2))


def _badge(value: str) -> str:
    label = domain.STATUS_LABELS.get(value, value)
    cls = STATUS_CLASS.get(value, "")
    return f'<span class="badge {cls}">{e(label or value)}</span>'


def _nav(active: str = "") -> str:
    links = "".join(
        f'<a class="nav-link{" active" if active == href else ""}" href="{href}">{e(label)}</a>'
        for href, label in NAV
    )
    return f'<nav class="nav" aria-label="主导航">{links}</nav>'


def layout(title: str, body: str, active: str = "", message: str = "", error: str = "") -> str:
    notice = f'<div class="notice" role="status">{e(message)}</div>' if message else ""
    alert = f'<div class="alert" role="alert">{e(error)}</div>' if error else ""
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} · {e(domain.TITLE)}</title>
<style>
:root {{
  --paper: #f3efe4; --paper-2: #fffdf7; --ink: #24302a; --muted: #667168;
  --line: #d8d0bd; --leaf: #245c45; --leaf-2: #dce9df; --amber: #b1741e;
  --clay: #9c4f36; --shadow: 0 18px 46px rgba(39, 50, 42, .1);
}}
* {{ box-sizing: border-box; }}
html {{ background: var(--paper); }}
body {{
  margin: 0; color: var(--ink); background:
    radial-gradient(980px 520px at 88% -8%, #e2ebdf 0, transparent 62%),
    linear-gradient(180deg, #f8f4e9, #efe9dc 74%);
  font: 15px/1.65 "Iowan Old Style", "Palatino Linotype", "Songti SC", serif;
  overflow-wrap: anywhere;
}}
a {{ color: var(--leaf); text-decoration-thickness: 1px; text-underline-offset: 3px; }}
.shell {{ max-width: 1180px; margin: 0 auto; padding: 0 24px 54px; }}
.header {{ display: flex; align-items: center; justify-content: space-between; gap: 16px;
  padding: 20px 0 16px; border-bottom: 1px solid var(--line); flex-wrap: wrap; }}
.brand {{ display: flex; gap: 11px; align-items: center; color: var(--ink); text-decoration: none; }}
.mark {{ width: 38px; height: 38px; border-radius: 12px 4px 12px 4px; display: grid; place-items: center;
  background: var(--leaf); color: #f8f2e4; font: 600 17px/1 ui-monospace, monospace;
  box-shadow: inset 0 0 0 4px #3f8062; }}
.brand strong {{ font-size: 19px; letter-spacing: .01em; display: block; }}
.brand small {{ color: var(--muted); font: 10px/1.2 ui-monospace, monospace; letter-spacing: .17em; }}
.nav {{ display: flex; gap: 4px; flex-wrap: wrap; }}
.nav-link {{ color: var(--muted); padding: 7px 9px; border-radius: 999px; text-decoration: none;
  font: 13px/1.4 ui-sans-serif, system-ui, sans-serif; }}
.nav-link:hover, .nav-link.active {{ color: var(--leaf); background: var(--leaf-2); }}
.notice, .alert {{ margin: 16px 0; padding: 10px 14px; border-radius: 12px;
  font: 13px/1.5 ui-sans-serif, system-ui, sans-serif; }}
.notice {{ background: #e2efe4; border: 1px solid #b8d7bf; }}
.alert {{ background: #f8e2d8; border: 1px solid #dfb09c; color: #6f2d1c; }}
.hero {{ padding: 54px 0 26px; display: grid; grid-template-columns: 1.3fr .7fr; gap: 24px; align-items: end; }}
.eyebrow {{ font: 10px/1.4 ui-monospace, monospace; letter-spacing: .18em; color: var(--clay); text-transform: uppercase; }}
h1 {{ font-size: clamp(40px, 6vw, 72px); line-height: .98; margin: 10px 0 18px; font-weight: 500; letter-spacing: -.035em; }}
h2 {{ font-size: clamp(23px, 3vw, 32px); line-height: 1.14; margin: 28px 0 10px; font-weight: 500; }}
h3 {{ font-size: 17px; margin: 0 0 7px; font-weight: 650; }}
.lede {{ font-size: 18px; color: #425047; max-width: 700px; margin: 0 0 20px; }}
.actions {{ display: flex; gap: 9px; flex-wrap: wrap; }}
.btn {{ display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  background: var(--leaf); color: #fef9ef; border: 1px solid var(--leaf); padding: 9px 14px;
  border-radius: 9px; font: 13px/1.2 ui-sans-serif, system-ui, sans-serif; text-decoration: none; cursor: pointer; }}
.btn:hover {{ background: #1c4c38; }}
.btn.secondary {{ background: transparent; color: var(--leaf); }}
.btn.danger {{ background: transparent; color: var(--clay); border-color: #d2a08c; }}
.btn.small {{ padding: 5px 9px; font-size: 12px; }}
.panel {{ background: rgba(255, 253, 247, .82); border: 1px solid var(--line); border-radius: 17px;
  padding: 21px; box-shadow: var(--shadow); min-width: 0; overflow-wrap: anywhere; }}
.hero-card {{ background: #21332a; color: #e9efe2; border-color: #21332a; }}
.hero-card .muted {{ color: #b9c8ba; }}
.muted {{ color: var(--muted); }}
.mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; overflow-wrap: anywhere; }}
.grid {{ display: grid; gap: 14px; }}
.grid > * {{ min-width: 0; }}
.grid.two {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
.grid.three {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
.stats {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin: 24px 0 8px; }}
.stat {{ background: var(--paper-2); border: 1px solid var(--line); border-radius: 13px; padding: 15px; }}
.stat .n {{ font-size: 32px; line-height: 1; display: block; margin-bottom: 6px; }}
.stat .l {{ font: 12px/1.3 ui-sans-serif, system-ui, sans-serif; color: var(--muted); }}
.section-head {{ display: flex; align-items: baseline; justify-content: space-between; gap: 12px;
  margin: 32px 0 9px; border-bottom: 1px solid var(--line); padding-bottom: 7px; }}
.section-head h2, .section-head h3 {{ margin: 0; }}
.toolbar {{ display: flex; gap: 9px; flex-wrap: wrap; align-items: end; margin: 14px 0; }}
.toolbar label {{ margin: 0; }}
.toolbar input, .toolbar select {{ max-width: 260px; }}
.card {{ background: var(--paper-2); border: 1px solid var(--line); border-radius: 15px; padding: 17px; }}
.card + .card {{ margin-top: 11px; }}
.badge {{ display: inline-flex; align-items: center; border-radius: 999px; padding: 3px 9px;
  font: 11px/1.4 ui-sans-serif, system-ui, sans-serif; background: #ece8dc; color: #59645b; }}
.badge.ok {{ background: var(--leaf-2); color: #28543e; }}
.badge.warn {{ background: #f4e2bd; color: #735014; }}
.badge.muted {{ background: #e8e3d6; color: #6d736b; }}
.fact {{ font-size: 18px; margin: 7px 0; }}
.meta {{ color: var(--muted); font-size: 13px; }}
.checks {{ list-style: none; padding: 0; margin: 9px 0 0; }}
.checks li {{ padding: 6px 0; border-bottom: 1px dashed var(--line); font-size: 13px; }}
.checks li:last-child {{ border-bottom: 0; }}
.check-ok::before {{ content: "✓"; color: var(--leaf); margin-right: 6px; }}
.check-no::before {{ content: "!"; color: var(--clay); margin-right: 6px; font-weight: 700; }}
label {{ display: block; font: 12px/1.5 ui-sans-serif, system-ui, sans-serif; color: #455147; margin-bottom: 13px; }}
input, select, textarea {{ width: 100%; margin-top: 5px; padding: 9px 10px; border: 1px solid #cfc7b4;
  border-radius: 8px; background: #fffdf8; color: var(--ink); font: inherit; }}
input:focus, select:focus, textarea:focus, .btn:focus-visible, a:focus-visible, summary:focus-visible {{
  outline: 3px solid #93c3a6; outline-offset: 2px; }}
textarea {{ min-height: 112px; resize: vertical; }}
.form-card {{ max-width: 760px; }}
.form-row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 13px; }}
details {{ border: 1px solid var(--line); border-radius: 11px; padding: 11px 13px; background: #fffdf7; margin: 9px 0; }}
summary {{ cursor: pointer; font: 13px/1.5 ui-sans-serif, system-ui, sans-serif; }}
pre {{ overflow: auto; background: #25322b; color: #e9efe3; border-radius: 11px; padding: 13px;
  font: 12px/1.55 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; max-width: 100%;
  white-space: pre-wrap; word-break: break-word; }}
.table-wrap {{ overflow-x: auto; max-width: 100%; border: 1px solid var(--line); border-radius: 12px; }}
table {{ width: 100%; border-collapse: collapse; font: 13px/1.5 ui-sans-serif, system-ui, sans-serif; min-width: 620px; }}
th, td {{ text-align: left; padding: 9px 11px; border-bottom: 1px solid var(--line); vertical-align: top; }}
th {{ background: #f0ebdf; font-weight: 650; }}
tr:last-child td {{ border-bottom: 0; }}
.timeline {{ list-style: none; padding: 0; margin: 0; }}
.timeline li {{ border-left: 2px solid #b8cbb9; margin-left: 5px; padding: 0 0 15px 17px; position: relative; }}
.timeline li::before {{ content: ""; width: 8px; height: 8px; background: var(--leaf); border-radius: 50%; position: absolute; left: -5px; top: 7px; }}
.footer {{ border-top: 1px solid var(--line); margin-top: 40px; padding-top: 15px; color: var(--muted);
  font: 12px/1.6 ui-sans-serif, system-ui, sans-serif; }}
.empty {{ padding: 42px 22px; text-align: center; border: 1px dashed #c8bfab; border-radius: 17px; background: rgba(255,253,247,.55); }}
.skip {{ position: absolute; left: -9999px; }}
.skip:focus {{ left: 12px; top: 12px; background: #fff; padding: 8px 10px; z-index: 9; }}
@media (max-width: 900px) {{
  .hero {{ grid-template-columns: 1fr; }} .grid.two, .grid.three {{ grid-template-columns: 1fr; }}
}}
@media (max-width: 640px) {{
  .shell {{ padding: 0 15px 34px; }} .header {{ padding-top: 13px; }}
  .stats {{ grid-template-columns: 1fr 1fr; }} .form-row {{ grid-template-columns: 1fr; }}
  h1 {{ font-size: 42px; }} .hero {{ padding-top: 28px; }} .hide-sm {{ display: none; }}
  .panel, .card {{ padding: 15px; }}
}}
</style>
</head>
<body>
<a class="skip" href="#main">跳到主要内容</a>
<div class="shell">
<header class="header">
  <a class="brand" href="/app"><span class="mark" aria-hidden="true">RB</span><span><strong>Response Bench</strong><small>BLIND EVALUATION</small></span></a>
  {_nav(active)}
</header>
{notice}{alert}
<main id="main">{body}</main>
<footer class="footer">
  Response Bench {e(domain.VERSION)} · 盲评优先 · 评分/成本/延迟三维选型 ·
  <a href="/api/health">健康检查</a>
</footer>
</div>
</body></html>"""


def _status_badge(item: dict[str, Any]) -> str:
    return _badge(item["result"].get("status", "awaiting_scores"))


def _eval_card(item: dict[str, Any]) -> str:
    result = item["result"]
    winner = result.get("winner_label") or ""
    if winner:
        winner_text = f"{winner} 胜出 · {float(result.get('margin') or 0):.3f} 分差"
    else:
        winner_text = f"{len(result.get('blind', []))} 条输出待评分"
    return f"""<article class="card">
  <div class="actions" style="justify-content:space-between;align-items:center">
    <h3><a href="/app/evals/{e(item['id'])}">{e(result.get('task', item['id']))}</a></h3>{_status_badge(item)}
  </div>
  <p class="fact">{e(winner_text)}</p>
  <p class="meta">{e(result.get('summary', ''))} · {len(result.get('rubric', []))} 个评分项</p>
</article>"""


def landing() -> str:
    body = f"""
<section class="hero">
  <div>
    <div class="eyebrow">盲评 · 可解释选型</div>
    <h1>先不看名字，<br>再看谁写得好。</h1>
    <p class="lede">{e(domain.TAGLINE)} 评分前只展示 A/B/C 标签、输出文本和评分项；评分提交后才揭示模型、成本与延迟。</p>
    <div class="actions">
      <a class="btn" href="/app">进入工作台</a>
      <a class="btn secondary" href="/app/evals/new">新建一次盲评</a>
      <a class="btn secondary" href="/help">看使用边界</a>
    </div>
  </div>
  <div class="panel hero-card">
    <div class="eyebrow">一条盲评的生命周期</div>
    <p class="mono">awaiting_scores → scored → approved → archived</p>
    <p>评分前隐藏模型名；评分后保留每个评分项、成本、延迟、胜出差距和重评历史。</p>
    <p class="muted mono">BYOK 可选 · 每次外发逐次确认 · Key 服务端加密</p>
  </div>
</section>
<section class="grid three">
  <div class="card"><h3>盲评区不泄露模型</h3><p class="muted">新建后只展示标签与文本。模型名、成本和延迟都锁在评分后的揭示区。</p></div>
  <div class="card"><h3>评分可回查</h3><p class="muted">每个评分项单独录入；权重自动归一化；同分时先比成本，再比延迟。</p></div>
  <div class="card"><h3>外发可确认</h3><p class="muted">判断、解释、生成、观察先走本地规则；切到 BYOK 后，请求先预览，再逐次确认。</p></div>
</section>
"""
    return layout("先盲评，再选型", body, "/app")


def workbench(
    items: list[dict[str, Any]],
    stats: dict[str, int],
    run_counts: dict[str, int],
    message: str = "",
    error: str = "",
) -> str:
    cards = "".join(_eval_card(item) for item in items[:5]) or '<div class="empty">还没有盲评。先建一条，看看哪条输出真正值得采用。</div>'
    body = f"""
<section class="hero" style="padding-top:36px">
  <div><div class="eyebrow">工作台</div><h1 style="font-size:clamp(34px,4.8vw,54px)">这批输出，<br>哪条更值得用？</h1>
  <p class="lede">把同一业务任务的多条模型输出放到同一张盲评表上，先按评分项打分，再结合成本与延迟决定采用哪条。</p></div>
  <div class="panel"><div class="eyebrow">AI 运行</div><p class="fact">本地 {run_counts.get('local', 0)} 次 · BYOK {run_counts.get('byok', 0)} 次</p>
  <p class="meta">共 {run_counts.get('total', 0)} 条运行记录</p><a class="btn secondary small" href="/app/ai">查看运行记录</a></div>
</section>
<section class="stats">
  <div class="stat"><span class="n">{stats.get('total', 0)}</span><span class="l">盲评总数</span></div>
  <div class="stat"><span class="n">{stats.get('awaiting_scores', 0)}</span><span class="l">待评分</span></div>
  <div class="stat"><span class="n">{stats.get('scored', 0)}</span><span class="l">已评分</span></div>
  <div class="stat"><span class="n">{stats.get('approved', 0)}</span><span class="l">已采用</span></div>
</section>
<div class="section-head"><h2>最近盲评</h2><a href="/app/evals">查看全部 →</a></div>
<section class="grid two">{cards}</section>
"""
    return layout("工作台", body, "/app", message, error)


def evals_page(
    items: list[dict[str, Any]],
    status: str = "",
    q: str = "",
    message: str = "",
    error: str = "",
) -> str:
    options = '<option value="">全部状态</option>' + "".join(
        f'<option value="{key}"{" selected" if status == key else ""}>{e(label)}</option>'
        for key, label in domain.STATUS_LABELS.items()
    )
    cards = "".join(_eval_card(item) for item in items) or '<div class="empty">没有匹配的盲评。调整筛选或新建一条。</div>'
    body = f"""
<div class="section-head" style="margin-top:26px"><div><div class="eyebrow">Blind evaluations</div><h1 style="font-size:42px;margin:4px 0 0">盲评</h1></div>
<a class="btn" href="/app/evals/new">新建盲评</a></div>
<form class="toolbar" method="get" action="/app/evals">
  <label>搜索任务 / 摘要<input name="q" value="{e(q)}" placeholder="退款安抚邮件"></label>
  <label>状态<select name="status">{options}</select></label>
  <button class="btn secondary" type="submit">筛选</button>
  <a class="btn secondary" href="/app/evals">清除</a>
</form>
<section class="grid two">{cards}</section>
"""
    return layout("盲评", body, "/app/evals", message, error)


def render_field(field: dict[str, Any], value: Any = "") -> str:
    name = e(field["name"])
    label = e(field["label"])
    required = " required" if field.get("required") else ""
    placeholder = e(field.get("placeholder", ""))
    current = e(value)
    if field.get("type") == "textarea":
        control = f'<textarea name="{name}" rows="7" placeholder="{placeholder}"{required}>{current}</textarea>'
    elif field.get("type") == "select":
        opts = "".join(
            f'<option value="{e(option)}"{" selected" if str(value) == str(option) else ""}>{e(option)}</option>'
            for option in field.get("options", [])
        )
        control = f'<select name="{name}"{required}>{opts}</select>'
    else:
        control = f'<input name="{name}" type="{e(field.get("type", "text"))}" value="{current}" placeholder="{placeholder}"{required}>'
    return f'<label>{label}{control}</label>'


def new_page(form: dict[str, Any] | None = None, error: str = "") -> str:
    form = form or {}
    defaults = {
        "task": "写一封退款安抚邮件",
        "brief": "客户因延迟发货要求退款；语气真诚，给出处理时限，不承诺额外赔偿。",
        "outputs": (
            "model-alpha | 您好，退款申请已收到，我们会在 3 个工作日内完成处理。\n"
            "model-beta | 非常抱歉这次延误给您带来不便。退款申请已受理，我们会在 3 个工作日内完成，并在处理后短信告知您。\n"
            "model-gamma | 您的退款已进入审核，请耐心等待。"
        ),
        "costs": "model-alpha | 0.0012 | 850\nmodel-beta | 0.0040 | 1200\nmodel-gamma | 0.0008 | 600",
        "rubric": "共情 | 0.4\n清晰 | 0.3\n可执行 | 0.3",
    }
    values = {**defaults, **form}
    fields = "".join(render_field(field, values.get(field["name"], "")) for field in domain.FIELDS[:2])
    textareas = "".join(render_field(field, values.get(field["name"], "")) for field in domain.FIELDS[2:])
    body = f"""
<div class="section-head" style="margin-top:26px"><div><div class="eyebrow">New evaluation</div><h1 style="font-size:40px;margin:4px 0 0">新建盲评</h1></div>
<a class="btn secondary" href="/app/evals">返回列表</a></div>
<form class="panel form-card" method="post" action="/app/evals/create">
  {fields}{textareas}
  <div class="actions"><button class="btn" type="submit">建立并进入盲评</button><a class="btn secondary" href="/app/evals">取消</a></div>
</form>
<p class="meta">每条输出一行，模型名只用于评分后的揭示；评分项权重会自动归一化。成本与延迟是人工输入，不是供应商实时报价。</p>
"""
    return layout("新建盲评", body, "/app/evals/new", error=error)


def _check_list(item: dict[str, Any]) -> str:
    rows = "".join(
        f'<li class="{"check-ok" if check["ok"] else "check-no"}"><strong>{e(check["label"])}</strong> · {e(check["detail"])}</li>'
        for check in item["result"].get("checks", [])
    )
    return f'<ul class="checks">{rows}</ul>'


def _run_rows(runs: list[dict[str, Any]]) -> str:
    if not runs:
        return '<div class="empty">还没有 AI 运行记录。</div>'
    items = []
    for run in runs[:10]:
        output = run.get("output", {})
        title = output.get("title") or output.get("summary") or output.get("verdict") or run["capability"]
        items.append(
            f'<li><div class="actions" style="justify-content:space-between;align-items:center">'
            f'<a href="/app/ai/runs/{e(run["id"])}">{e(CAP_LABELS.get(run["capability"], run["capability"]))} · {e(title)}</a>'
            f'<span class="badge">{e(run.get("provider", ""))}</span></div>'
            f'<div class="meta">{e(run.get("created_at", ""))} · {run.get("latency_ms", 0)}ms · '
            f'{run.get("input_tokens", 0)}→{run.get("output_tokens", 0)} tokens</div></li>'
        )
    return f'<ul class="timeline">{"".join(items)}</ul>'


def _blind_rows(item: dict[str, Any]) -> str:
    result = item["result"]
    ranked = {row["label"]: row for row in result.get("ranking", [])}
    rows = []
    for row in result.get("blind", []):
        scored = ranked.get(row["label"])
        if scored:
            criteria = " · ".join(f"{key} {value:g}" for key, value in scored["criteria"].items())
            rows.append(
                f"<tr><td><strong>{e(row['label'])}</strong></td><td>{e(row['text'])}</td>"
                f"<td>{e(scored['model'])}</td><td>{e(criteria)}</td><td>{scored['score']:.3f}</td>"
                f"<td>${scored['cost']:.6f}</td><td>{scored['latency']}ms</td></tr>"
            )
        else:
            rows.append(
                f"<tr><td><strong>{e(row['label'])}</strong></td><td>{e(row['text'])}</td>"
                f"<td colspan='5' class='muted'>评分提交后揭示模型、成本与延迟</td></tr>"
            )
    return "".join(rows) or '<tr><td colspan="7">没有输出。</td></tr>'


def detail_page(
    item: dict[str, Any],
    runs: list[dict[str, Any]],
    pending: dict[str, Any] | None,
    message: str = "",
    error: str = "",
) -> str:
    result = item["result"]
    ranking = result.get("ranking", [])
    winner = ranking[0] if ranking else None
    winner_card = (
        f'<p class="fact">{e(winner["label"])} · {e(winner["model"])}</p>'
        f'<p class="meta">{winner["score"]:.3f} 分 · ${winner["cost"]:.6f} · {winner["latency"]}ms · '
        f'与第二名差距 {float(result.get("margin") or 0):.3f}</p>'
        f'<p class="meta">评分来源：{e("模型 · " + str(result.get("scored_by", "")) if result.get("score_source") == "model" else "手工 · " + str(result.get("scored_by", "")))}</p>'
        f'<p class="meta">{e(result.get("summary", ""))}</p>'
        if winner
        else '<p class="fact">尚未评分</p><p class="meta">评分前模型名不会出现在盲评区。</p>'
    )
    score_value = e(result.get("scores_raw", "")) if ranking else ""
    action_forms = "".join(
        f'<form method="post" action="/app/evals/{e(item["id"])}/act" style="display:inline">'
        f'<input type="hidden" name="action" value="{e(action["value"])}">'
        f'<input type="hidden" name="note" value="本机评审人">'
        f'<button class="btn secondary small" type="submit">{e(action["label"])}</button></form>'
        for action in domain.ACTIONS
        if action["value"] != "score"
    )
    ai_forms = "".join(
        f'<form method="post" action="/app/evals/{e(item["id"])}/ai/{cap["key"]}" class="card" style="margin-top:10px">'
        f'<h3>{e(cap["label"])}</h3><p class="muted">{e(cap["hint"])}</p>'
        f'<label>补充说明（可选）<input name="note" placeholder="例如：只看评分前两名"></label>'
        f'<button class="btn small" type="submit">生成预览</button></form>'
        for cap in domain.CAPABILITIES
    )
    pending_panel = ""
    if pending:
        pending_panel = (
            f'<div class="card" style="border-color:#d7b36d"><h3>有待确认请求</h3>'
            f'<p class="muted">{e(pending.get("capability", ""))} · {e(pending.get("created_at", ""))}</p>'
            f'<a class="btn small" href="/app/ai/pending/{e(pending["id"])}">查看并逐次确认</a></div>'
        )
    history = "".join(
        f'<li>{e(row.get("at", ""))} · {e(row.get("winner_label", ""))} / {e(row.get("winner", ""))} · {e(row.get("status", ""))}</li>'
        for row in result.get("history", [])
    ) or "<li>暂无重评历史。</li>"
    rubric_rows = "".join(
        f"<tr><td>{e(row['name'])}</td><td>{float(row['input_weight']):g}</td><td>{float(row['weight']):.3f}</td></tr>"
        for row in result.get("rubric", [])
    )
    snapshot = ""
    if result.get("ranking"):
        snapshot = f"<details><summary>查看原始评测快照</summary><pre>{_json(domain.snapshot(result))}</pre></details>"
    body = f"""
<div class="section-head" style="margin-top:24px"><div><div class="eyebrow">{len(result.get('blind', []))} 条盲评输出</div>
<h1 style="font-size:40px;margin:4px 0 0">{e(result.get('task', item['id']))}</h1></div>{_status_badge(item)}</div>
<div class="actions" style="margin-bottom:14px">{action_forms}<a class="btn secondary small" href="/app/evals/{e(item['id'])}/export">导出 JSON</a>
<a class="btn secondary small" href="/app/evals">返回列表</a></div>
<section class="grid two">
  <div class="panel"><div class="eyebrow">Current winner</div>{winner_card}
  <p>{e(result.get('decision_reason', ''))}</p>
  <p class="mono">request_id {e(result.get('request_id', ''))} · {e(result.get('decided_at', ''))}</p></div>
  <div class="panel"><div class="eyebrow">Checks</div>{_check_list(item)}</div>
</section>
<div class="section-head"><h2>盲评区</h2><span class="meta">评分前只展示标签与文本</span></div>
<div class="table-wrap"><table><thead><tr><th>标签</th><th>输出</th><th>模型</th><th>评分项</th><th>得分</th><th>成本</th><th>延迟</th></tr></thead>
<tbody>{_blind_rows(item)}</tbody></table></div>
<div class="section-head"><h2>评分</h2><span class="meta">0-5 分，0.5 步长；每行 标签 | 评分项=分数</span></div>
<section class="grid two">
<form class="panel" method="post" action="/app/evals/{e(item['id'])}/act">
  <input type="hidden" name="action" value="score">
  <label>逐项评分<textarea name="scores" rows="7" placeholder="A | 共情=4 | 清晰=5 | 可执行=4">{score_value}</textarea></label>
  <label>评分人<input name="note" value="{e(result.get('scored_by', '本机评审人'))}"></label>
  <p class="meta">这是手工评分路径，记录会标为 manual，不会伪装成模型评测完成。优先使用上方“模型评分”。</p>
  <button class="btn secondary" type="submit">保存手工评分并重算排名</button>
</form>
<div class="card"><h3>评分项</h3><div class="table-wrap"><table><thead><tr><th>评分项</th><th>输入权重</th><th>归一化</th></tr></thead><tbody>{rubric_rows}</tbody></table></div>
<p class="meta">同分时先比成本，再比延迟；评分只覆盖当前这批输出。</p></div>
</section>
<div class="section-head"><h2>模型能力</h2><span class="meta">模型评分是主路径；BYOK 逐次确认，缺失时如实失败</span></div>
<section class="grid two">{ai_forms}</section>
{pending_panel}
<div class="section-head"><h2>AI 运行</h2><a href="/app/ai">全部记录 →</a></div>{_run_rows(runs)}
<div class="section-head"><h3>重评历史</h3></div><ul class="timeline">{history}</ul>
{snapshot}
"""
    return layout(result.get("task", "盲评详情"), body, "/app/evals", message, error)


def ai_page(runs: list[dict[str, Any]], counts: dict[str, int]) -> str:
    rows = "".join(
        f'<tr><td><a href="/app/ai/runs/{e(run["id"])}">{e(CAP_LABELS.get(run["capability"], run["capability"]))}</a></td>'
        f"<td>{e(run.get('record_id', ''))}</td><td>{e(run.get('provider', ''))}</td>"
        f"<td>{e(run.get('model', ''))}</td><td>{run.get('latency_ms', 0)}ms</td>"
        f"<td class='hide-sm'>{e(run.get('created_at', ''))}</td></tr>"
        for run in runs
    ) or '<tr><td colspan="6">还没有 AI 运行记录。</td></tr>'
    body = f"""
<div class="section-head" style="margin-top:26px"><div><div class="eyebrow">AI audit</div><h1 style="font-size:40px;margin:4px 0 0">AI 运行记录</h1></div>
<a class="btn secondary" href="/app">返回工作台</a></div>
<p class="lede">本地 {counts.get('local', 0)} 次 · BYOK {counts.get('byok', 0)} 次 · 共 {counts.get('total', 0)} 次。BYOK 调用必须从待确认页发起。</p>
<div class="table-wrap"><table><thead><tr><th>能力</th><th>评测 ID</th><th>来源</th><th>模型</th><th>耗时</th><th class="hide-sm">时间</th></tr></thead><tbody>{rows}</tbody></table></div>
"""
    return layout("AI 运行记录", body, "/app/ai")


def run_detail(run: dict[str, Any]) -> str:
    output = run.get("output", {})
    output_title = output.get("title") or output.get("summary") or output.get("verdict") or run.get("capability")
    body = f"""
<div class="section-head" style="margin-top:24px"><div><div class="eyebrow">{e(run.get('provider', ''))} · {e(run.get('capability', ''))}</div>
<h1 style="font-size:38px;margin:4px 0 0">{e(output_title)}</h1></div>
<a class="btn secondary" href="/app/ai">返回记录</a></div>
<section class="grid two">
  <div class="panel"><h3>运行信息</h3><p class="meta">评测 {e(run.get('record_id', ''))} · 模型 {e(run.get('model', ''))}</p>
  <p class="meta">{run.get('latency_ms', 0)}ms · {run.get('input_tokens', 0)}→{run.get('output_tokens', 0)} tokens · {e(run.get('created_at', ''))}</p></div>
  <div class="panel"><h3>输出</h3><pre>{_json(output)}</pre></div>
</section>
<div class="section-head"><h3>输入与请求快照</h3></div><pre>{_json(run.get('input', {}))}</pre>
"""
    return layout("AI 运行详情", body, "/app/ai")


def pending_page(pending: dict[str, Any], record: dict[str, Any], error: str = "") -> str:
    result = record["result"]
    if pending.get("status", "pending") == "pending":
        actions = f"""<form method="post" action="/app/ai/pending/{e(pending['id'])}/confirm">
    <input type="hidden" name="record_id" value="{e(record['id'])}">
    <p class="muted">点击确认即表示允许这次请求发往预览中的端点。不会自动重试，也不会把 Key 写入页面。</p>
    <button class="btn" type="submit">确认并发送</button>
  </form>
  <form method="post" action="/app/ai/pending/{e(pending['id'])}/cancel" style="margin-top:10px">
    <input type="hidden" name="record_id" value="{e(record['id'])}">
    <button class="btn secondary" type="submit">取消请求</button>
  </form>"""
    else:
        actions = f"""<p class="muted">这次确认已失效，不能继续发送。请回到评测页重新生成请求。</p>
  <a class="btn secondary" href="/app/evals/{e(record['id'])}">返回评测</a>"""
    body = f"""
<div class="section-head" style="margin-top:24px"><div><div class="eyebrow">Confirmation required</div>
<h1 style="font-size:40px;margin:4px 0 0">确认后再外发</h1></div>{_badge(pending.get('status', 'pending'))}</div>
<p class="lede">这是发给 {e(pending.get('model', ''))} 的一次请求。确认前不会发起网络请求；配置、评测或发送内容发生变化时，原确认会作废。</p>
<section class="grid two">
  <div class="panel"><h3>请求预览</h3><pre>{e(pending.get('preview', ''))}</pre>
  <p class="meta">端点 {e(pending.get('request_json', {}).get('endpoint', ''))}</p>
  <p class="meta">消息 {len(pending.get('messages', []))} 条 · 步骤 {pending.get('step', 0)}</p>
  <p class="meta">请求摘要 <span class="mono">{e(pending.get('request_digest', ''))}</span></p>
  <p class="meta">配置摘要 <span class="mono">{e(pending.get('config_digest', ''))}</span></p>
  <p class="meta">评测版本 {pending.get('record_version', 0)} · {e(result.get('task', ''))}</p></div>
  <div class="panel"><h3>确认操作</h3>
  {actions}</div>
</section>
<details><summary>查看完整请求消息</summary><pre>{_json(pending.get('messages', []))}</pre></details>
<details><summary>查看已执行工具历史</summary><pre>{_json(pending.get('tool_history', []))}</pre></details>
"""
    return layout("确认模型请求", body, "", error=error)


def settings_page(settings: dict[str, Any], message: str = "", error: str = "") -> str:
    key_status = (
        f'已保存，指纹 {e(settings.get("api_key_fingerprint", ""))}'
        if settings.get("api_key_saved")
        else "未保存"
    )
    selected_local = " selected" if settings.get("mode") == "local" else ""
    selected_byok = " selected" if settings.get("mode") == "byok" else ""
    body = f"""
<div class="section-head" style="margin-top:26px"><div><div class="eyebrow">BYOK</div><h1 style="font-size:40px;margin:4px 0 0">模型设置</h1></div>
<a class="btn secondary" href="/app">返回工作台</a></div>
<form class="panel form-card" method="post" action="/app/settings/ai">
  <label>模式<select name="mode"><option value="local"{selected_local}>本地规则（不发网络请求）</option><option value="byok"{selected_byok}>BYOK（OpenAI 兼容端点）</option></select></label>
  <label>基础地址<input name="base_url" value="{e(settings.get('base_url', ''))}" placeholder="https://api.openai.com/v1"></label>
  <label>模型名<input name="model_name" value="{e(settings.get('model_name', ''))}" placeholder="gpt-4o-mini"></label>
  <div class="form-row">
    <label>超时秒数<input name="timeout_seconds" type="number" min="1" max="60" value="{e(settings.get('timeout_seconds', 20))}"></label>
    <label>输出 tokens<input name="max_output_tokens" type="number" min="64" max="4000" value="{e(settings.get('max_output_tokens', 900))}"></label>
  </div>
  <label>每日 BYOK 请求上限<input name="daily_limit" type="number" min="1" max="200" value="{e(settings.get('daily_limit', 20))}"></label>
  <label>API Key（留空保持不变）<input name="api_key" type="password" autocomplete="off" placeholder="sk-..."></label>
  <p class="meta">Key 状态：{key_status}。Key 只在服务端加密保存，浏览器不会读回明文。</p>
  <label><span><input name="clear_key" type="checkbox" value="1" style="width:auto;margin-right:6px">清除已保存 Key</span></label>
  <button class="btn" type="submit">保存设置</button>
</form>
<div class="card"><h3>边界</h3><p class="muted">本地模式用确定性规则产出判断/解释/生成/观察结果；BYOK 模式才会访问配置的 OpenAI 兼容端点。没有多租户认证、细粒度权限或真实供应商 SLA 验证。</p></div>
"""
    return layout("模型设置", body, "/app/settings/ai", message, error)


def help_page() -> str:
    body = """
<div class="section-head" style="margin-top:26px"><div><div class="eyebrow">Boundaries</div><h1 style="font-size:42px;margin:4px 0 0">怎么用，哪里不能信</h1></div>
<a class="btn secondary" href="/app">进入工作台</a></div>
<section class="grid two">
<div class="card"><h3>盲评规则</h3><p class="muted">新建后只展示 A/B/C 标签和输出文本；评分提交前不展示模型名、成本或延迟。评分覆盖全部标签与全部评分项；权重自动归一化。</p></div>
<div class="card"><h3>排名规则</h3><p class="muted">加权得分高者胜出；同分先比单次成本，再比延迟。排名是这批输出与这套评分项下的结论，不是模型整体能力的证明。</p></div>
<div class="card"><h3>BYOK 外发</h3><p class="muted">切换到 BYOK 后，四项能力先创建待确认请求，展示端点、模型、消息数、输出上限、评测版本与摘要；确认后才发起一次请求。配置或评测变化会让原确认作废。</p></div>
<div class="card"><h3>不声称</h3><p class="muted">当前是单机单用户工作台，不做多租户认证、权限隔离、真实账单对账、供应商 SLA 保证或屏幕阅读器全量验收。</p></div>
</section>
"""
    return layout("帮助与边界", body, "/help")


def empty(title: str, text: str, actions: str = "") -> str:
    return f'<div class="empty"><h2>{e(title)}</h2><p class="muted">{e(text)}</p>{actions}</div>'
