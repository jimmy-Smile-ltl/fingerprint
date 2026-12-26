"""Summary, HTML / Markdown reports and console output for the fingerprint eval harness.

The HTML report is a single self-contained static page: inline CSS only, no
JavaScript, no CDN, CSP ``default-src 'none'; style-src 'unsafe-inline'``.
Every dynamic string is HTML-escaped.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

VERDICT_LABELS = {"pass": "通过", "warn": "告警", "fail": "失败", "incomplete": "不完整"}
STATUS_LABELS = {"pass": "通过", "warn": "告警", "fail": "失败", "na": "不适用"}
AXIS_LABELS = {
    "completeness": "完整度",
    "stability": "稳定性",
    "consistency": "一致性",
    "stealth": "隐蔽性",
    "isolation": "隔离性",
}
FINDING_AXIS_LABELS = {"consistency": "一致性", "stealth": "隐蔽", "isolation": "隔离"}
CATEGORY_LABELS = {"ordinary": "普通", "fingerprint": "指纹"}


def esc(value):
    if value is None:
        return "—"
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(x) for x in value)
    return html.escape(str(value), quote=True)


def _fmt(value):
    if value is None:
        return "—"
    if isinstance(value, float):
        text = ("%.1f" % value).rstrip("0").rstrip(".")
        return text or "0"
    return str(value)


def _short(value, limit=12):
    text = str(value or "")
    return text if len(text) <= limit else text[:limit] + "…"


def _attr(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def _verdict_pill(verdict):
    label = VERDICT_LABELS.get(verdict, verdict or "—")
    return '<span class="pill %s">%s</span>' % (_attr(verdict or "na"), esc(label))


def _status_pill(status):
    label = STATUS_LABELS.get(status, status or "—")
    return '<span class="pill %s">%s</span>' % (_attr(status or "na"), esc(label))


def _score_class(value):
    if value is None:
        return "score score-na"
    if value >= 80:
        return "score score-hi"
    if value >= 50:
        return "score score-mid"
    return "score score-lo"


def _score_span(value):
    return '<span class="%s">%s</span>' % (_score_class(value), esc(_fmt(value)))


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

def build_summary(results, groups, defaults, generated_at, session_name=""):
    matrix = {}
    for result in results:
        signals = result.get("signals") or {}
        tls = result.get("tls") or {}
        matrix[result["target"]["id"]] = {
            "verdict": result.get("verdict"),
            "category": result["target"].get("category"),
            "kind": result["target"].get("kind"),
            "browserVersion": result.get("browserVersion") or "",
            "visitorId": signals.get("visitorId") or "",
            "canvasHash": signals.get("canvasHash") or "",
            "audioHash": signals.get("audioHash") or "",
            "ja3Hash": tls.get("ja3Hash") or "",
            "ja3NormalizedHash": tls.get("normalizedHash") or "",
            "elapsed": signals.get("elapsed"),
            "runs": result.get("runs") or {},
        }
    return {
        "schemaVersion": 1,
        "generatedAt": generated_at,
        "session": session_name,
        "defaults": defaults,
        "targets": results,
        "groups": groups,
        "matrix": matrix,
    }


def write_reports(session_dir, summary):
    session_dir = Path(session_dir)
    session_dir.mkdir(parents=True, exist_ok=True)
    summary_path = session_dir / "summary.json"
    html_path = session_dir / "report.html"
    md_path = session_dir / "report.md"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    html_path.write_text(render_html(summary), encoding="utf-8")
    md_path.write_text(render_markdown(summary), encoding="utf-8")
    return {"summary": str(summary_path), "html": str(html_path), "md": str(md_path)}


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

CSS = """
:root {
  color-scheme: light dark;
  --bg: #f5f3ec;
  --panel: #fffdf8;
  --panel-2: #efede4;
  --ink: #1f221c;
  --muted: #666b60;
  --line: #ddd9cc;
  --accent: #2f5d50;
  --accent-soft: #e2eee8;
  --pass: #1c7448; --pass-bg: #e1f2e7;
  --warn: #925c00; --warn-bg: #faf0d8;
  --fail: #ad3327; --fail-bg: #fae4e0;
  --na: #6c7167; --na-bg: #ebe9e2;
  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
  --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #12140f;
    --panel: #1a1d16;
    --panel-2: #23271e;
    --ink: #e9e7dc;
    --muted: #a1a695;
    --line: #313628;
    --accent: #8cc7b1;
    --accent-soft: #1e3029;
    --pass: #7dd9a3; --pass-bg: #173322;
    --warn: #f0c36a; --warn-bg: #352911;
    --fail: #f09085; --fail-bg: #3a1b17;
    --na: #a4a897; --na-bg: #292c23;
  }
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0; background: var(--bg); color: var(--ink);
  font-family: var(--sans); font-size: 14px; line-height: 1.55;
}
.wrap { max-width: 1280px; margin: 0 auto; padding: 36px 24px 64px; }
header.top { margin-bottom: 28px; }
.eyebrow {
  margin: 0 0 6px; font-size: 12px; letter-spacing: .14em; text-transform: uppercase;
  color: var(--accent); font-weight: 700;
}
h1 { margin: 0 0 10px; font-size: clamp(26px, 4vw, 36px); line-height: 1.15; letter-spacing: -0.01em; }
.lede { margin: 0 0 18px; max-width: 78ch; color: var(--muted); font-size: 15px; }
.meta { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; }
.meta div { background: var(--panel); border: 1px solid var(--line); border-radius: 999px; padding: 3px 12px; font-size: 12px; color: var(--muted); }
.meta b { color: var(--ink); font-weight: 600; }
.meta code, code, .mono { font-family: var(--mono); font-size: 12px; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 22px 0 4px; }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 14px 16px; }
.card .k { font-size: 12px; color: var(--muted); }
.card .v { font-size: 26px; font-weight: 700; letter-spacing: -0.02em; margin-top: 2px; }
.card .s { font-size: 12px; color: var(--muted); }
section { margin-top: 34px; }
h2 { font-size: 19px; margin: 0 0 4px; letter-spacing: -0.01em; }
.sub { margin: 0 0 14px; color: var(--muted); font-size: 13px; max-width: 92ch; }
.scroll { overflow-x: auto; border: 1px solid var(--line); border-radius: 14px; background: var(--panel); }
table { border-collapse: collapse; width: 100%; }
th, td { padding: 9px 12px; text-align: left; vertical-align: top; border-top: 1px solid var(--line); }
thead th { border-top: 0; font-size: 12px; color: var(--muted); font-weight: 600; white-space: nowrap; }
tbody tr:first-child td { border-top: 0; }
td.nowrap, th.nowrap { white-space: nowrap; }
td.uawrap { min-width: 190px; max-width: 270px; word-break: break-all; font-family: var(--mono); font-size: 11.5px; }
td.wrapcell { min-width: 140px; max-width: 300px; word-break: break-word; }
.dense { font-size: 12.5px; }
.dense th, .dense td { padding: 8px 10px; }
.pill { display: inline-block; padding: 1px 9px; border-radius: 999px; font-size: 12px; font-weight: 700; white-space: nowrap; }
.pill.pass { color: var(--pass); background: var(--pass-bg); }
.pill.warn { color: var(--warn); background: var(--warn-bg); }
.pill.fail { color: var(--fail); background: var(--fail-bg); }
.pill.incomplete, .pill.na { color: var(--na); background: var(--na-bg); }
.score { font-variant-numeric: tabular-nums; font-weight: 700; }
.score-hi { color: var(--pass); } .score-mid { color: var(--warn); } .score-lo { color: var(--fail); }
.score-na { color: var(--na); font-weight: 500; }
.dim { color: var(--na); }
.target-card { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; margin-top: 14px; overflow: hidden; }
.target-card > summary { cursor: pointer; padding: 14px 16px; display: flex; flex-wrap: wrap; gap: 10px; align-items: center; list-style: none; }
.target-card > summary::-webkit-details-marker { display: none; }
.target-card > summary::before { content: "▸"; color: var(--muted); font-size: 12px; margin-right: 2px; }
.target-card[open] > summary::before { content: "▾"; }
.target-card > summary h3 { margin: 0; font-size: 16px; }
.target-card > summary .grow { flex: 1 1 auto; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chip { font-size: 12px; background: var(--panel-2); border-radius: 999px; padding: 2px 10px; color: var(--muted); white-space: nowrap; }
.chip b { color: var(--ink); }
.card-body { border-top: 1px solid var(--line); padding: 4px 0 0; }
.card-body table th, .card-body table td { border-top: 1px solid var(--line); }
tr.row-na td { color: var(--muted); }
.note { margin: 12px 16px; color: var(--muted); font-size: 13px; }
.note code { color: var(--ink); }
.list { margin: 8px 0 0; padding-left: 20px; color: var(--muted); }
.list li { margin: 4px 0; }
.list b { color: var(--ink); }
.mono { font-family: var(--mono); }
.hash { font-family: var(--mono); font-size: 12px; }
.section-empty { color: var(--muted); background: var(--panel); border: 1px dashed var(--line); border-radius: 14px; padding: 14px 16px; }
footer { margin-top: 44px; color: var(--muted); font-size: 12px; border-top: 1px solid var(--line); padding-top: 14px; }
@media (max-width: 640px) { .wrap { padding: 24px 14px 48px; } }
"""


def render_html(summary):
    generated_at = summary.get("generatedAt") or ""
    session = summary.get("session") or ""
    results = summary.get("targets") or []
    groups = summary.get("groups") or {}
    matrix = summary.get("matrix") or {}

    verdict_counts = {"pass": 0, "warn": 0, "fail": 0, "incomplete": 0}
    for result in results:
        verdict_counts[result.get("verdict", "incomplete")] = verdict_counts.get(result.get("verdict", "incomplete"), 0) + 1
    total_runs = sum((result.get("runs") or {}).get("total", 0) for result in results)
    failed_runs = sum((result.get("runs") or {}).get("failed", 0) for result in results)
    tls_hashes = [m.get("ja3Hash") for m in matrix.values() if m.get("ja3Hash")]
    env_missing = sum(1 for r in results if r.get("signals") and r["signals"].get("envPresent") is False)

    parts = []
    parts.append("<!doctype html>")
    parts.append('<html lang="zh-CN">')
    parts.append("<head>")
    parts.append('<meta charset="utf-8">')
    parts.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    parts.append('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">')
    parts.append("<title>浏览器指纹评测报告 · %s</title>" % esc(session or generated_at))
    parts.append("<style>%s</style>" % CSS)
    parts.append("</head>")
    parts.append("<body>")
    parts.append('<div class="wrap">')

    # ---- header ----
    parts.append('<header class="top">')
    parts.append('<p class="eyebrow">指纹评测台 · Fingerprint Evaluation</p>')
    parts.append("<h1>浏览器指纹评测报告</h1>")
    parts.append(
        '<p class="lede">用同一套 28 维检测脚本（<code>test_fp.html</code>）在浏览器外部采集 '
        '<b>%d</b> 个目标、<b>%d</b> 次运行，再按完整性 / 稳定性 / 一致性 / 隐蔽性 / 隔离性对比'
        '「普通浏览器 vs 指纹浏览器」。评测台只读采集结果，不修改、不伪造任何指纹值。</p>'
        % (len(results), total_runs)
    )
    parts.append('<div class="meta">')
    parts.append('<div>生成时间 <b>%s</b></div>' % esc(generated_at))
    if session:
        parts.append('<div>会话 <b class="mono">%s</b></div>' % esc(session))
    parts.append('<div>目标 <b>%d</b></div>' % len(results))
    parts.append('<div>运行 <b>%d</b>（失败 %d）</div>' % (total_runs, failed_runs))
    parts.append('<div>JA3 已捕获 <b>%d</b> 个目标</div>' % len(tls_hashes))
    parts.append("</div>")
    parts.append("</header>")

    # ---- overview cards ----
    parts.append('<section id="overview" aria-label="总览">')
    parts.append('<div class="cards">')
    parts.append('<div class="card"><div class="k">结论分布</div><div class="v">%d <span class="s">通过</span></div>'
                 '<div class="s">告警 %d · 失败 %d · 不完整 %d</div></div>'
                 % (verdict_counts.get("pass", 0), verdict_counts.get("warn", 0),
                    verdict_counts.get("fail", 0), verdict_counts.get("incomplete", 0)))
    ordinary = sum(1 for r in results if r["target"].get("category") == "ordinary")
    fingerprint = sum(1 for r in results if r["target"].get("category") == "fingerprint")
    parts.append('<div class="card"><div class="k">目标构成</div><div class="v">%d / %d</div>'
                 '<div class="s">普通浏览器 / 指纹浏览器</div></div>' % (ordinary, fingerprint))
    parts.append('<div class="card"><div class="k">失败运行</div><div class="v">%d</div>'
                 '<div class="s">共 %d 次运行</div></div>' % (failed_runs, total_runs))
    parts.append('<div class="card"><div class="k">隔离性分组</div><div class="v">%d</div>'
                 '<div class="s">同 group 含多 profile 的组</div></div>' % len(groups))
    parts.append("</div>")
    parts.append("</section>")

    # ---- matrix ----
    parts.append('<section id="matrix">')
    parts.append("<h2>目标对比矩阵</h2>")
    parts.append('<p class="sub">结论表示「像不像一台干净一致的真实浏览器」：任一条强矛盾（fail）→ 失败；'
                 '有运行失败或完整度 &lt; 70 → 不完整；有弱告警 → 告警；否则通过。分数是诊断参考，不是好坏评分。</p>')
    parts.append('<div class="scroll"><table>')
    parts.append("<thead><tr>"
                 '<th>目标</th><th>类别</th><th>浏览器版本</th><th>结论</th>'
                 '<th title="supplemental 18 项可用比例">完整度</th>'
                 '<th title="同目标多轮运行一致性">稳定性</th>'
                 '<th title="跨信号规则得分">一致性</th>'
                 '<th title="自动化 / 篡改 / 噪声扣分后">隐蔽性</th>'
                 '<th title="同 group 多 profile 区分度">隔离性</th>'
                 '<th>TLS JA3</th><th>visitorId</th><th>耗时</th></tr></thead><tbody>')
    for result in results:
        target = result["target"]
        tid = target["id"]
        m = matrix.get(tid) or {}
        signals = result.get("signals") or {}
        axes = result.get("axes") or {}
        tls = result.get("tls") or {}
        parts.append("<tr>")
        parts.append('<td class="nowrap"><b>%s</b><div class="dim mono">%s</div></td>' % (esc(target.get("label") or tid), esc(tid)))
        parts.append('<td class="nowrap">%s</td>' % esc(CATEGORY_LABELS.get(target.get("category"), target.get("category"))))
        parts.append('<td class="nowrap mono">%s</td>' % esc(result.get("browserVersion") or "—"))
        parts.append('<td class="nowrap">%s</td>' % _verdict_pill(result.get("verdict")))
        parts.append('<td class="nowrap">%s</td>' % _score_span(axes.get("completeness")))
        parts.append('<td class="nowrap">%s</td>' % _score_span(axes.get("stability")))
        parts.append('<td class="nowrap">%s</td>' % _score_span(axes.get("consistency")))
        parts.append('<td class="nowrap">%s</td>' % _score_span(axes.get("stealth")))
        parts.append('<td class="nowrap">%s</td>' % _score_span(axes.get("isolation")))
        ja3 = tls.get("ja3Hash") or ""
        if ja3:
            extra = ""
            if tls.get("stable") is True:
                extra = ' <span class="dim" title="多轮 JA3 完全一致">✓</span>'
            elif tls.get("normalizedStable") is True:
                extra = ' <span class="dim" title="TLS 扩展顺序每次不同（Chromium 置换），归一化集合一致">≈</span>'
            parts.append('<td class="nowrap"><span class="hash" title="%s">%s</span>%s</td>' % (_attr(ja3), esc(_short(ja3, 12)), extra))
        else:
            parts.append('<td class="nowrap dim">—</td>')
        vid = signals.get("visitorId") or ""
        parts.append('<td class="nowrap"><span class="hash" title="%s">%s</span></td>' % (_attr(vid), esc(_short(vid, 12))))
        parts.append('<td class="nowrap mono">%s</td>' % esc((str(signals.get("elapsed")) + " ms") if signals.get("elapsed") else "—"))
        parts.append("</tr>")
    parts.append("</tbody></table></div>")
    parts.append("</section>")

    # ---- key signals ----
    parts.append('<section id="signals">')
    parts.append("<h2>关键信号对比</h2>")
    parts.append('<p class="sub">取自每个目标的首次有效运行。UA、platform、Client Hints、WebGL 渲染器、时区/语言、'
                 '屏幕与硬件、自动化信号与多视点出口 IP 放在一起看，最容易发现「单点改了、别处没跟上」。窄屏下表格可左右滚动。</p>')
    parts.append('<div class="scroll"><table class="dense">')
    parts.append("<thead><tr><th>目标</th><th>User-Agent</th><th>platform / CH</th><th>WebGL 渲染器</th>"
                 "<th>时区 / 语言</th><th>屏幕 / 硬件</th><th>字体 / 自动化 / 篡改</th><th>出口 IP 多视点</th></tr></thead><tbody>")
    for result in results:
        target = result["target"]
        s = result.get("signals")
        parts.append("<tr>")
        parts.append('<td class="nowrap"><b>%s</b></td>' % esc(target.get("label") or target["id"]))
        if not s:
            parts.append('<td colspan="7" class="dim">%s</td>' % esc("; ".join(result.get("notes") or ["没有有效运行"])))
            parts.append("</tr>")
            continue
        parts.append('<td class="uawrap">%s</td>' % esc(s.get("userAgent") or "—（旧报告无 env）"))
        plat = s.get("platform") or "—"
        ch = s.get("chPlatform")
        ch_text = ("CH %s" % ch) if ch else "CH —"
        parts.append('<td class="wrapcell"><span class="mono">%s</span><br><span class="dim">%s</span></td>' % (esc(plat), esc(ch_text)))
        parts.append('<td class="wrapcell mono">%s</td>' % esc(s.get("webglRenderer") or "—"))
        langs = ", ".join(str(x) for x in (s.get("languages") or [])[:4])
        parts.append('<td class="wrapcell"><span class="mono">%s</span><br><span class="dim">%s</span></td>' % (esc(s.get("timeZone") or "—"), esc(langs or s.get("language") or "—")))
        screen = s.get("screen") or {}
        scr = ("%s×%s" % (screen.get("width"), screen.get("height"))) if screen.get("width") else "—"
        hw_line = "DPR %s · cores %s · mem %s GB · touch %s" % (
            _fmt(s.get("dpr")), _fmt(s.get("hardwareConcurrency")),
            _fmt(s.get("deviceMemory")), _fmt(s.get("maxTouchPoints")))
        parts.append('<td class="wrapcell"><span class="mono">%s</span><br><span class="dim">%s</span></td>' % (esc(scr), esc(hw_line)))
        fonts_text = "字体 %s 扩展 / %s 核心" % (_fmt(s.get("fontsInstalled")), _fmt(s.get("fontListCount")))
        issues = s.get("automationIssues") or []
        warnings = s.get("automationWarnings") or []
        auto_text = "自动化 问题 %d · 告警 %d" % (len(issues), len(warnings))
        bot_kinds = s.get("automationBotKinds") or []
        if bot_kinds:
            auto_text += " · BotD " + ", ".join(str(x) for x in bot_kinds)
        tamper_text = "篡改 %s · 结构 %s" % (_fmt(s.get("tamperPatched")), _fmt(s.get("tamperStructuralBad")))
        detail = "; ".join(str(x) for x in issues + warnings)
        parts.append('<td class="wrapcell"><span class="mono">%s</span><br><span class="dim">%s</span><br><span class="dim">%s</span>%s</td>' % (
            esc(fonts_text), esc(auto_text), esc(tamper_text),
            ('<br><span class="dim">%s</span>' % esc(detail)) if detail else '',
        ))
        dom = s.get("ipDomesticMasked") or "—"
        out = s.get("ipOverseasMasked") or "—"
        cf = s.get("ipCloudflareMasked")
        route_ok = s.get("ipRouteConsistent")
        route_text = "一致" if route_ok is True else "不一致（分流/代理）" if route_ok is False else "无法比较"
        google_reach = s.get("googleReachable")
        google_text = " · Google " + ("可达" if google_reach is True else "不可达" if google_reach is False else "—")
        cf_text = (" / CF %s" % esc(cf)) if cf else ""
        parts.append('<td class="wrapcell"><span class="mono">国内 %s · 海外 %s%s</span><br><span class="dim">%s%s</span></td>' % (
            esc(dom), esc(out), cf_text, esc(route_text), esc(google_text)))
        parts.append("</tr>")
    parts.append("</tbody></table></div>")
    if env_missing:
        parts.append('<p class="note">有 %d 个目标的报告不含 <code>env</code> 快照（旧版报告或手动导入的旧 JSON），'
                     '依赖 UA 的一致性规则会显示为「不适用」。</p>' % env_missing)
    parts.append("</section>")

    # ---- per-target details ----
    parts.append('<section id="details">')
    parts.append("<h2>逐目标检查明细</h2>")
    parts.append('<p class="sub">点击目标展开。每条规则给出 通过 / 告警 / 失败 / 不适用；告警多为环境差异，失败才是强矛盾。</p>')
    for index, result in enumerate(results):
        target = result["target"]
        axes = result.get("axes") or {}
        counts = result.get("counts") or {}
        open_attr = " open" if index == 0 else ""
        parts.append('<details class="target-card"%s>' % open_attr)
        parts.append("<summary>")
        parts.append('<span class="grow"><h3>%s</h3><span class="dim mono">%s · %s · %s</span></span>'
                     % (esc(target.get("label") or target["id"]), esc(target["id"]),
                        esc(CATEGORY_LABELS.get(target.get("category"), target.get("category"))),
                        esc(target.get("kind"))))
        parts.append(_verdict_pill(result.get("verdict")))
        parts.append('<span class="chips">'
                     '<span class="chip">完整度 <b>%s</b></span>'
                     '<span class="chip">稳定性 <b>%s</b></span>'
                     '<span class="chip">一致性 <b>%s</b></span>'
                     '<span class="chip">隐蔽性 <b>%s</b></span>'
                     '<span class="chip">隔离性 <b>%s</b></span>'
                     '<span class="chip">通过 <b>%s</b> / 告警 <b>%s</b> / 失败 <b>%s</b> / 不适用 <b>%s</b></span>'
                     '</span>'
                     % (_fmt(axes.get("completeness")), _fmt(axes.get("stability")), _fmt(axes.get("consistency")),
                        _fmt(axes.get("stealth")), _fmt(axes.get("isolation")),
                        counts.get("pass", 0), counts.get("warn", 0), counts.get("fail", 0), counts.get("na", 0)))
        parts.append("</summary>")
        parts.append('<div class="card-body">')

        # findings table
        if result.get("findings"):
            parts.append('<div class="scroll"><table>')
            parts.append("<thead><tr><th>状态</th><th>维度</th><th>检查</th><th>说明</th></tr></thead><tbody>")
            for finding in result["findings"]:
                status = finding.get("status") or "na"
                row_class = ' class="row-na"' if status == "na" else ""
                parts.append("<tr%s><td class=\"nowrap\">%s</td><td class=\"nowrap\">%s</td><td class=\"nowrap\">%s</td><td>%s</td></tr>" % (
                    row_class, _status_pill(status),
                    esc(FINDING_AXIS_LABELS.get(finding.get("axis"), finding.get("axis"))),
                    esc(finding.get("title")), esc(finding.get("detail")),
                ))
            parts.append("</tbody></table></div>")
        else:
            parts.append('<p class="note">没有有效运行，无法执行规则。</p>')

        # stability fields
        stability = result.get("stability")
        if stability:
            unstable = [f["field"] for f in stability.get("fields", []) if not f.get("stable")]
            parts.append('<p class="note">稳定性：%d 轮运行，%d 个字段稳定；visitorId %s。%s</p>' % (
                stability.get("runsCompared", 0),
                sum(1 for f in stability.get("fields", []) if f.get("stable")),
                "稳定" if stability.get("visitorIdStable") else "<b>不稳定</b>",
                ("不稳定字段: " + ", ".join(esc(x) for x in unstable)) if unstable else "",
            ))
        elif result.get("runs", {}).get("total", 0) < 2:
            parts.append('<p class="note">稳定性：只有 1 次运行，未计算。</p>')

        # stealth penalties
        stealth = result.get("stealth")
        if stealth and stealth.get("penalties"):
            items = "".join("<li>%s：−%s</li>" % (esc(p["reason"]), esc(p["points"])) for p in stealth["penalties"])
            parts.append('<p class="note">隐蔽性扣分（100 起）：</p><ul class="list">%s</ul>' % items)

        # notes / diagnostics
        if result.get("notes"):
            items = "".join("<li>%s</li>" % esc(note) for note in result["notes"])
            parts.append('<p class="note">诊断备注：</p><ul class="list">%s</ul>' % items)

        parts.append("</div></details>")
    parts.append("</section>")

    # ---- isolation ----
    parts.append('<section id="isolation">')
    parts.append("<h2>隔离性矩阵</h2>")
    parts.append('<p class="sub">同一 group 下的不同 profile 应当得到不同的 visitorId 与身份组件。'
                 '「重合」不一定是错（同一台机器的 WebGL/屏幕/时区天然会重合），但重合项越多、越容易被关联。</p>')
    if not groups:
        parts.append('<p class="section-empty">本次没有共享 group 的多个 profile，未计算隔离性。'
                     '要评测指纹浏览器的多开隔离，在配置里让多个目标共用 <code>group</code>、使用不同 <code>profile</code>。</p>')
    else:
        for group_name, info in groups.items():
            parts.append('<div class="scroll" style="margin-top:12px"><table>')
            profiles = info.get("profiles") or []
            parts.append("<thead><tr><th>字段</th>%s<th>结论</th></tr></thead><tbody>" % "".join(
                "<th>%s</th>" % esc(p) for p in profiles))
            parts.append('<tr><td colspan="%d"><b>group %s</b> · 隔离性 %s · visitorId %s</td></tr>' % (
                len(profiles) + 2, esc(group_name), _score_span(info.get("score")),
                "不同 ✓" if info.get("visitorIdDistinct") else ("相同 ✗" if info.get("visitorIdDistinct") is False else "—"),
            ))
            for field in info.get("fields") or []:
                values = field.get("values") or {}
                cells = "".join('<td class="wrapcell mono">%s</td>' % esc(values.get(p)) for p in profiles)
                verdict_text = "不同" if field.get("distinct") else "重合"
                pill_class = "pass" if field.get("distinct") else "warn"
                parts.append("<tr><td class=\"nowrap mono\">%s</td>%s<td class=\"nowrap\"><span class=\"pill %s\">%s</span></td></tr>"
                             % (esc(field.get("field")), cells, pill_class, verdict_text))
            parts.append("</tbody></table></div>")
    parts.append("</section>")

    # ---- TLS ----
    parts.append('<section id="tls">')
    parts.append("<h2>TLS / JA3 指纹</h2>")
    parts.append('<p class="sub">浏览器访问本地一次性 TCP 监听端口时抓到的 ClientHello。IP 字面量没有 SNI，'
                 '只在本次评测的目标之间横向比较（Chromium 系通常聚在一起，Firefox 不同），不推断对应哪个浏览器版本。'
                 'Chromium 会随机排列 TLS 扩展顺序，所以完整 JA3 hash 每次连接可能不同；'
                 '「归一化 JA3」把套件/扩展/组排序后再哈希，用于跨轮与跨目标比较。</p>')
    any_tls = any((r.get("tls") or {}).get("attempted") for r in results)
    if not any_tls:
        parts.append('<p class="section-empty">本次运行时 TLS 采集未启用（<code>--no-tls</code>）。</p>')
    else:
        parts.append('<div class="scroll"><table>')
        parts.append("<thead><tr><th>目标</th><th>JA3 hash</th><th>归一化 JA3</th><th>多轮稳定</th><th>ALPN</th><th>TLS 版本</th>"
                     "<th>cipher / ext / group</th><th>捕获</th></tr></thead><tbody>")
        for result in results:
            tls = result.get("tls") or {}
            parts.append("<tr>")
            parts.append('<td class="nowrap"><b>%s</b></td>' % esc(result["target"].get("label") or result["target"]["id"]))
            ja3 = tls.get("ja3Hash")
            normalized = tls.get("normalizedHash")
            parts.append('<td class="nowrap"><span class="hash" title="%s">%s</span></td>' % (_attr(ja3 or ""), esc(_short(ja3 or "", 20) if ja3 else "—")))
            parts.append('<td class="nowrap"><span class="hash" title="%s">%s</span></td>' % (_attr(normalized or ""), esc(_short(normalized or "", 16) if normalized else "—")))
            stable = tls.get("stable")
            normalized_stable = tls.get("normalizedStable")
            if stable is True:
                stable_text = "完全一致"
            elif stable is False and normalized_stable is True:
                stable_text = "集合一致（顺序不同）"
            elif stable is False:
                stable_text = "不一致"
            else:
                stable_text = ""
            parts.append('<td class="nowrap">%s</td>' % (esc(stable_text) if stable_text else '<span class="dim">—</span>'))
            parts.append('<td class="nowrap mono">%s</td>' % esc(", ".join(str(x) for x in (tls.get("alpn") or [])) or "—"))
            parts.append('<td class="nowrap mono">%s</td>' % esc(", ".join(str(x) for x in (tls.get("supportedVersions") or [])) or "—"))
            parts.append('<td class="nowrap mono">%s / %s / %s</td>' % (
                esc(_fmt(tls.get("cipherCount"))), esc(_fmt(tls.get("extensionCount"))), esc(_fmt(tls.get("groupCount")))))
            parts.append('<td class="nowrap">%s</td>' % esc("%s / %s" % (tls.get("capturedCount", 0), tls.get("runCount", 0))))
            parts.append("</tr>")
        parts.append("</tbody></table></div>")
    parts.append("</section>")

    # ---- method ----
    parts.append('<section id="method">')
    parts.append("<h2>方法与边界</h2>")
    parts.append('<ul class="list">'
                 '<li><b>检测脚本</b>：直接加载仓库里的 <code>test_fp.html</code>，等它自动完成 28 个维度并读取 '
                 '<code>window._lastReport</code>；评测台不修改探测逻辑，也不注入任何伪装。</li>'
                 '<li><b>自动化基线 vs 干净基线</b>：Playwright / Patchright 启动的浏览器默认带 <code>webdriver</code> '
                 '等自动化信号，被判失败属预期；<code>chrome</code> / <code>edge</code> 直接用浏览器自己的参数启动（无 '
                 '<code>--enable-automation</code>），更接近普通用户浏览器。</li>'
                 '<li><b>无头与软件渲染</b>：headless 或虚拟机常见 SwiftShader / llvmpipe，规则只给告警并跳过 WebGL↔OS 判定。</li>'
                 '<li><b>稳定性</b>：只比对 curated 的稳定字段，排除 WebRTC 候选、电池、权限、媒体设备、语音列表（异步加载）等瞬态值；'
                 '同一 profile 的 Canvas / Audio 噪声必须跨轮一致。</li>'
                 '<li><b>隔离性</b>：只在同 group 至少两个 profile 时计算；共享 WebGL / 屏幕 / 时区是正常现象，'
                 '只把 visitorId 相同视为失败。</li>'
                 '<li><b>手动导入</b>：指纹浏览器不方便自动化时，在页面点「复制报告 JSON」后放进 '
                 '<code>eval/inbox/&lt;target-id&gt;/</code>；旧报告缺少 <code>env</code>（UA / 屏幕快照）时相关规则为「不适用」。</li>'
                 '<li><b>JA3 与扩展置换</b>：Chromium 每次连接会随机排列 TLS 扩展顺序，完整 JA3 hash 多轮可能不同；'
                 '「归一化 JA3」对套件 / 扩展 / 组排序后再哈希，<code>summary.json</code> 中为 <code>tls.normalizedHash</code>。</li>'
                 '<li><b>分数含义</b>：四轴分数均为 0–100 的诊断值，仅供参考；结论以强矛盾（fail）与运行是否完整为准。</li>'
                 '</ul>')
    parts.append("</section>")

    parts.append("<footer>")
    parts.append("指纹评测台 · 生成于 %s · 原始 runs 与 summary.json 位于同一会话目录。" % esc(generated_at))
    parts.append("</footer>")
    parts.append("</div></body></html>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

def _md_cell(value):
    text = value if isinstance(value, str) else _fmt(value) if isinstance(value, (int, float)) or value is None else str(value)
    return (text or "—").replace("|", "\\|").replace("\n", " ")


def render_markdown(summary):
    results = summary.get("targets") or []
    groups = summary.get("groups") or {}
    lines = []
    lines.append("# 浏览器指纹评测报告")
    lines.append("")
    lines.append("- 生成时间：%s" % (summary.get("generatedAt") or ""))
    if summary.get("session"):
        lines.append("- 会话：`%s`" % summary["session"])
    lines.append("- 目标：%d；调用 `test_fp.html`（28 维）在外部采集，评测台不修改、不伪造任何指纹值。" % len(results))
    lines.append("")
    lines.append("结论含义：像不像一台干净一致的真实浏览器 —— 任一条强矛盾 → 失败；运行失败或完整度 < 70 → 不完整；有弱告警 → 告警；否则通过。")
    lines.append("")
    lines.append("## 对比矩阵")
    lines.append("")
    lines.append("| 目标 | 类别 | 浏览器版本 | 结论 | 完整度 | 稳定性 | 一致性 | 隐蔽性 | 隔离性 | JA3 | visitorId |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for result in results:
        target = result["target"]
        axes = result.get("axes") or {}
        tls = result.get("tls") or {}
        signals = result.get("signals") or {}
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            _md_cell(target.get("label") or target["id"]),
            _md_cell(CATEGORY_LABELS.get(target.get("category"), target.get("category"))),
            _md_cell(result.get("browserVersion") or "—"),
            _md_cell(VERDICT_LABELS.get(result.get("verdict"), result.get("verdict"))),
            _md_cell(axes.get("completeness")), _md_cell(axes.get("stability")),
            _md_cell(axes.get("consistency")), _md_cell(axes.get("stealth")),
            _md_cell(axes.get("isolation")),
            _md_cell(_short(tls.get("ja3Hash") or "", 12)),
            _md_cell(_short(signals.get("visitorId") or "", 12)),
        ))
    lines.append("")
    lines.append("> 注：Chromium 每次连接会重排 TLS 扩展顺序，完整 JA3 hash 多轮可能不同；`summary.json` 里的 `tls.normalizedHash` 是排序后的归一化值。")
    lines.append("")
    lines.append("## 逐目标要点")
    for result in results:
        target = result["target"]
        counts = result.get("counts") or {}
        lines.append("")
        lines.append("### %s (`%s`)" % (target.get("label") or target["id"], target["id"]))
        lines.append("")
        lines.append("- 结论：**%s**（通过 %d / 告警 %d / 失败 %d / 不适用 %d）" % (
            VERDICT_LABELS.get(result.get("verdict"), result.get("verdict")),
            counts.get("pass", 0), counts.get("warn", 0), counts.get("fail", 0), counts.get("na", 0)))
        if result.get("browserVersion"):
            lines.append("- 浏览器版本：%s" % result["browserVersion"])
        stability = result.get("stability")
        if stability:
            lines.append("- 稳定性：%d 轮，visitorId %s" % (
                stability.get("runsCompared", 0), "稳定" if stability.get("visitorIdStable") else "不稳定"))
        signals = result.get("signals") or {}
        if signals:
            lines.append("- WebGL 渲染器：%s" % (signals.get("webglRenderer") or "—"))
            bot_kinds = signals.get("automationBotKinds") or []
            lines.append("- 自动化问题：%s%s；篡改 %s 个" % (
                ", ".join(signals.get("automationIssues") or []) or "无",
                ("（BotD 信号: " + ", ".join(str(x) for x in bot_kinds) + "）") if bot_kinds else "",
                _fmt(signals.get("tamperPatched"))))
            if signals.get("wafFlags") is not None:
                lines.append("- WAF 挑战：webdriver 位掩码 %s；探针异常 %s 个，不支持 %s 个" % (
                    _fmt(signals.get("wafFlags")), _fmt(signals.get("wafProbeMismatches")),
                    _fmt(signals.get("wafProbeUnsupported"))))
            if signals.get("envAuditProperties") is not None:
                lines.append("- 环境属性审计：%s 项属性 / %s 个函数，异常 %s 项" % (
                    _fmt(signals.get("envAuditProperties")), _fmt(signals.get("envAuditFunctions")),
                    _fmt(signals.get("envAuditAnomalies"))))
            if signals.get("ipDomesticMasked") or signals.get("ipOverseasMasked"):
                route_ok = signals.get("ipRouteConsistent")
                route_text = "一致" if route_ok is True else "不一致（分流/代理）" if route_ok is False else "无法比较"
                ip_parts = ["国内 %s" % (signals.get("ipDomesticMasked") or "—"),
                            "海外 %s" % (signals.get("ipOverseasMasked") or "—")]
                if signals.get("ipCloudflareMasked"):
                    ip_parts.append("CF %s" % signals.get("ipCloudflareMasked"))
                ip_parts.append("路由 " + route_text)
                if signals.get("googleReachable") is not None:
                    ip_parts.append("Google " + ("可达" if signals.get("googleReachable") else "不可达"))
                lines.append("- 出口 IP 多视点：" + " · ".join(ip_parts))
        bad = [f for f in result.get("findings") or [] if f.get("status") in ("fail", "warn")]
        if bad:
            lines.append("- 告警 / 失败项：")
            for finding in bad:
                lines.append("  - [%s] %s：%s" % (
                    STATUS_LABELS.get(finding.get("status"), finding.get("status")),
                    finding.get("title"), finding.get("detail")))
        if result.get("notes"):
            lines.append("- 诊断备注：%s" % "；".join(str(x) for x in result["notes"]))
    if groups:
        lines.append("")
        lines.append("## 隔离性")
        for group_name, info in groups.items():
            lines.append("")
            lines.append("- **%s**：profiles %s；隔离性 %s；visitorId %s；重合字段：%s" % (
                group_name, ", ".join(info.get("profiles") or []), _fmt(info.get("score")),
                "不同" if info.get("visitorIdDistinct") else ("相同" if info.get("visitorIdDistinct") is False else "—"),
                ", ".join(info.get("sharedFields") or []) or "无"))
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Console table
# ---------------------------------------------------------------------------

def _pad(text, width):
    text = str(text)
    # East Asian wide characters count as 2 columns in a terminal.
    def cell_len(value):
        return sum(2 if ord(ch) > 0x2E7F else 1 for ch in value)
    length = cell_len(text)
    if length >= width:
        return text
    return text + " " * (width - length)


def print_console_table(summary):
    results = summary.get("targets") or []
    headers = ["目标", "结论", "完整", "稳定", "一致", "隐蔽", "隔离", "JA3", "visitorId"]
    rows = []
    for result in results:
        axes = result.get("axes") or {}
        signals = result.get("signals") or {}
        tls = result.get("tls") or {}
        rows.append([
            result["target"]["id"],
            VERDICT_LABELS.get(result.get("verdict"), str(result.get("verdict"))),
            _fmt(axes.get("completeness")),
            _fmt(axes.get("stability")),
            _fmt(axes.get("consistency")),
            _fmt(axes.get("stealth")),
            _fmt(axes.get("isolation")),
            _short(tls.get("ja3Hash") or "—", 12),
            _short(signals.get("visitorId") or "—", 12),
        ])
    widths = []
    for i, header in enumerate(headers):
        width = sum(2 if ord(ch) > 0x2E7F else 1 for ch in header)
        for row in rows:
            width = max(width, sum(2 if ord(ch) > 0x2E7F else 1 for ch in str(row[i])))
        widths.append(width + 2)
    print("  ".join(_pad(h, w) for h, w in zip(headers, widths)).rstrip())
    print("  ".join("-" * (w - 1) for w in widths).rstrip())
    for row in rows:
        print("  ".join(_pad(cell, w) for cell, w in zip(row, widths)).rstrip())
