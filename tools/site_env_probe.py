#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""site_env_probe.py — probe an arbitrary URL for browser-environment checks.

两种用法：

  CLI:
    python tools/site_env_probe.py https://example.com/page [--headed] [--wait 6] [--out DIR]

  本地探针服务（给 test_fp.html 的「站点环境检测」标签页调用）:
    python tools/site_env_probe.py --serve [--port 8799]
    然后打开 http://127.0.0.1:8799/test_fp.html →「站点环境检测」

它用本机 Chrome（Playwright；没有 channel=chrome 时回退到 Playwright Chromium）
真实访问目标 URL，收集：
  - 首屏状态码、Server、标题、是否拦截页
  - cookie 名称/长度（挑战类 cookie 给预览）、请求 host 统计
  - 内联脚本与外链脚本，并扫描环境检测关键词（navigator / screen / Canvas /
    WebGL / Audio / Function.prototype.toString / 描述符 / 键集 / eval / Worker …）
  - 常见 WAF / 反爬厂商线索（火山引擎 WAF、瑞数、加速乐、Akamai、Cloudflare 等）
  - 火山引擎 WAF 的 __waf_verification_challenge 与 _waf_verification_proof 解码
  - 在目标页面里运行 env_audit.js 得到的当前浏览器暴露面摘要

本项目仅用于自有或已获授权站点的环境检测研究；探针只绑定 127.0.0.1。
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import threading
import time
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_AUDIT_JS = REPO_ROOT / "env_audit.js"

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ---------------------------------------------------------------------------
# Detection rules
# ---------------------------------------------------------------------------

VENDORS = [
    {
        "id": "volcengine-waf",
        "name": "火山引擎 WAF（Volcengine Web 应用防火墙）",
        "regex": r"火山引擎|__waf_verification_challenge|_waf_verification_proof|_wafchallengeid|waf_verification",
    },
    {
        "id": "volcengine-tea",
        "name": "火山引擎增长分析（Tea / DataFinder）",
        "regex": r"gator\.volces\.com|__tea_cache|TeaAnalyticsObject|tea_cache_tokens|byted_acrawler",
    },
    {
        "id": "ruishu",
        "name": "瑞数（RiverSecurity）",
        "regex": r"\$_ts\.|\$_ts\b|r2mKa|r2mka|瑞数|rs-reverse",
    },
    {
        "id": "jsl",
        "name": "加速乐（Jiasule）",
        "regex": r"__jsl_clearance|jsl_clearance|go2048",
    },
    {
        "id": "aliyun-waf",
        "name": "阿里云 WAF / 盾",
        "regex": r"acw_sc__v2|aliyun_waf|aliyundun|\bawsc\b",
    },
    {
        "id": "akamai",
        "name": "Akamai Bot Manager",
        "regex": r"_abck|bm_sz|ak_bmsc|akamai[-_]?(?:bot|mgr|bmx|sensor)|ak_bm",
    },
    {
        "id": "cloudflare",
        "name": "Cloudflare",
        "regex": r"cf_clearance|__cf_chl|cf-chl|challenges\.cloudflare",
    },
    {
        "id": "geetest",
        "name": "极验（GeeTest）",
        "regex": r"geetest|gt_c_s|initGeetest",
    },
    {
        "id": "dingxiang",
        "name": "顶象（Dingxiang）",
        "regex": r"dx-captcha|captcha\.dingxiang|dingxiang",
    },
    {
        "id": "shumei",
        "name": "数美（Shumei）",
        "regex": r"fengkongcloud|sm-captcha|\bshumei\b",
    },
    {
        "id": "tencent-captcha",
        "name": "腾讯验证码（TCaptcha）",
        "regex": r"tcaptcha|TencentCaptcha",
    },
    {
        "id": "baidu-yundun",
        "name": "百度云防护 / 云加速",
        "regex": r"yunjiasu|yundun|__yjs_duid",
    },
    {
        "id": "bytedance-rmc",
        "name": "字节风控 / RMC 验证码",
        "regex": r"rmc-captcha|rmc\.bytedance|bytecaptcha",
    },
    {
        "id": "recaptcha",
        "name": "reCAPTCHA",
        "regex": r"grecaptcha|g-recaptcha|recaptcha/api",
    },
    {
        "id": "hcaptcha",
        "name": "hCaptcha",
        "regex": r"hcaptcha\.com|h-captcha",
    },
    {
        "id": "turnstile",
        "name": "Cloudflare Turnstile",
        "regex": r"challenges\.cloudflare\.com/turnstile|cf-turnstile",
    },
    {
        "id": "fingerprintjs",
        "name": "FingerprintJS",
        "regex": r"fingerprintjs|fpjs\.pro|FingerprintJS",
    },
    {
        "id": "sensorsdata",
        "name": "神策（Sensors Data）",
        "regex": r"sensorsdata|sensorsDataAnalytic|sa\.xpccdn",
    },
]

KEYWORD_RULES = [
    # 自动化 / headless / 注入痕迹
    ("自动化标记", "navigator.webdriver", r"navigator\.webdriver\b|\bwebdriver\b"),
    ("自动化标记", "Headless / headless", r"HeadlessChrome|\bheadless\b"),
    ("自动化标记", "CDP / Selenium 注入名", r"cdc_ado|\$cdc_|__webdriver|__selenium|__driver_evaluate|__fxdriver|domAutomation|_Selenium_IDE_Recorder|__nightmare|callPhantom|_phantom"),
    ("自动化标记", "Playwright / Puppeteer / Selenium", r"playwright|puppeteer|selenium|webdriverio|wdio"),
    ("自动化标记", "Electron / process", r"window\.process|\.electron\b"),
    # navigator / screen
    ("navigator", "userAgent", r"navigator\.userAgent|userAgent\b"),
    ("navigator", "platform", r"navigator\.platform|platform\b"),
    ("navigator", "languages / language", r"navigator\.languages?\b|\blanguages\b"),
    ("navigator", "hardwareConcurrency", r"hardwareConcurrency"),
    ("navigator", "deviceMemory", r"deviceMemory"),
    ("navigator", "maxTouchPoints", r"maxTouchPoints"),
    ("navigator", "plugins / mimeTypes", r"navigator\.plugins|\bplugins\.length|navigator\.mimeTypes|\bmimeTypes\.length"),
    ("navigator", "vendor / productSub / oscpu / buildID", r"productSub|oscpu|buildID|navigator\.vendor"),
    ("navigator", "userAgentData (UA-CH)", r"userAgentData|getHighEntropyValues"),
    ("navigator", "connection (rtt / effectiveType)", r"navigator\.connection|\beffectiveType\b|\brtt\b"),
    ("navigator", "permissions / notifications", r"navigator\.permissions|permissions\.query|Notification\.permission"),
    ("navigator", "getBattery / BatteryManager", r"getBattery|BatteryManager"),
    ("navigator", "mediaDevices / WebRTC", r"mediaDevices|RTCPeerConnection|getUserMedia|enumerateDevices"),
    ("screen", "screen.* / avail* / colorDepth", r"screen\.(width|height|availWidth|availHeight|colorDepth|pixelDepth)|availWidth|availHeight|colorDepth|pixelDepth"),
    ("screen", "devicePixelRatio", r"devicePixelRatio"),
    # Canvas / WebGL / Audio
    ("Canvas / WebGL / Audio", "canvas.toDataURL / toBlob", r"toDataURL|toBlob"),
    ("Canvas / WebGL / Audio", "canvas.getImageData", r"getImageData"),
    ("Canvas / WebGL / Audio", "2D 绘制 / 文本测量", r"CanvasRenderingContext2D|fillText|strokeText|measureText"),
    ("Canvas / WebGL / Audio", "WebGL getParameter / getExtension", r"getParameter|getExtension|WEBGL_debug_renderer_info|UNMASKED_"),
    ("Canvas / WebGL / Audio", "WebGL readPixels / clearColor", r"readPixels|clearColor|drawArrays|drawElements"),
    ("Canvas / WebGL / Audio", "AudioContext / OfflineAudioContext", r"OfflineAudioContext|AudioContext|createOscillator|createDynamicsCompressor"),
    ("Canvas / WebGL / Audio", "Audio 采样 / 渲染", r"getChannelData|startRendering|createAnalyser"),
    # 原型 / 描述符 / toString
    ("原型 / toString", "Function.prototype.toString / [native code]", r"Function\.prototype\.toString|toString\(\)\.length|\[native code\]|native code"),
    ("原型 / toString", "Object.prototype.toString / [[Class]]", r"Object\.prototype\.toString|\[object "),
    ("原型 / toString", "getOwnPropertyDescriptor", r"getOwnPropertyDescriptor"),
    ("原型 / toString", "getPrototypeOf / __proto__", r"getPrototypeOf|__proto__|setPrototypeOf"),
    ("原型 / toString", "hasOwnProperty / propertyIsEnumerable", r"hasOwnProperty|propertyIsEnumerable"),
    ("原型 / toString", "Symbol.toStringTag / Symbol", r"Symbol\.toStringTag|Symbol\.iterator|Symbol\.toPrimitive"),
    ("原型 / toString", "getOwnPropertyNames / Object.keys", r"getOwnPropertyNames|Object\.keys\("),
    ("原型 / toString", "new Function / eval", r"new Function|\beval\("),
    ("原型 / toString", "iframe contentWindow", r"contentWindow|contentDocument|createElement\(['\"]iframe"),
    # DOM / 上下文
    ("DOM / 上下文", "document.all", r"document\.all\b"),
    ("DOM / 上下文", "HTMLCollection / NodeList", r"HTMLCollection|NodeList|instanceof Array"),
    ("DOM / 上下文", "document.cookie", r"document\.cookie"),
    ("DOM / 上下文", "createElement('canvas')", r"createElement\(['\"]canvas"),
    ("DOM / 上下文", "visibilityState / hasFocus", r"visibilityState|hasFocus"),
    ("DOM / 上下文", "Worker / Blob / OffscreenCanvas", r"new Worker|createObjectURL|new Blob|OffscreenCanvas"),
    ("DOM / 上下文", "matchMedia", r"matchMedia"),
    ("DOM / 上下文", "CSS.supports / getComputedStyle", r"CSS\.supports|getComputedStyle"),
    # 系统 / 时间 / 存储
    ("系统 / 时间 / 存储", "Intl / timezone", r"Intl\.|resolvedOptions|timeZone|getTimezoneOffset|DateTimeFormat"),
    ("系统 / 时间 / 存储", "Date", r"new Date\(|Date\.now"),
    ("系统 / 时间 / 存储", "crypto", r"crypto\.subtle|getRandomValues|randomUUID"),
    ("系统 / 时间 / 存储", "fetch / XHR / sendBeacon", r"XMLHttpRequest|sendBeacon|\bfetch\("),
    ("系统 / 时间 / 存储", "localStorage / sessionStorage / indexedDB", r"localStorage|sessionStorage|indexedDB"),
    ("系统 / 时间 / 存储", "performance", r"performance\.now|performance\.timing"),
    ("系统 / 时间 / 存储", "Math quirks", r"Math\.(tan|sinh|expm1|log1p|atan2)"),
    ("系统 / 时间 / 存储", "WebAssembly", r"WebAssembly"),
]

WAF_BASE_LABELS = [
    "UA 哈希前缀", "浏览器主版本", "UA-CH 哈希", "platform", "首选语言",
    "webdriver 位掩码", "plugins 数", "mimeTypes 数", "hardwareConcurrency",
    "deviceMemory", "screen [w,h,aw,ah,depth,pix,dpr]", "maxTouchPoints",
]
WAF_PROBE_LABELS = {
    101: "CSS 网格布局测量",
    102: "Canvas 2D 像素回读",
    103: "Blob Worker 往返计算",
    104: "iframe 跨上下文 Number",
    105: "WebGL clear + readPixels",
    106: "Promise / setTimeout 时序",
    107: "结构检查（getter / Worker / Canvas）",
}

CHALLENGE_COOKIE_RE = re.compile(
    r"waf|ward|jsl|acw|abck|bm_sz|cf_|challenge|clearance|proof|verify", re.I
)
BLOCK_HINT_RE = re.compile(
    r"请求已被阻断|Web应用防火墙|Web 应用防火墙|访问被拒绝|Access Denied|"
    r"Just a moment|安全验证|人机验证|Forbidden|Attention Required",
    re.I,
)


def _snippet(text: str, start: int, end: int, radius: int = 70) -> str:
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    piece = text[left:right]
    piece = re.sub(r"\s+", " ", piece).strip()
    return piece[:260]


def _b64url_decode(value: str) -> Any:
    s = (value or "").strip().replace("-", "+").replace("_", "/")
    s += "=" * (-len(s) % 4)
    try:
        raw = base64.b64decode(s)
        text = raw.decode("utf-8", "replace")
    except Exception:
        return None
    try:
        return json.loads(text)
    except Exception:
        return text


def decode_waf_artifacts(html: str, cookies: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Decode Volcengine WAF challenge JSON and _waf_verification_proof cookie."""
    result: dict[str, Any] = {}
    m = re.search(
        r'<script[^>]*id=["\']__waf_verification_challenge["\'][^>]*>([\s\S]*?)</script>',
        html, re.I,
    )
    if m:
        try:
            challenge = json.loads(m.group(1).strip())
            token_decoded = _b64url_decode(challenge.get("token", "")) if isinstance(challenge.get("token"), str) else None
            result["challenge"] = {
                "v": challenge.get("v"),
                "cid": challenge.get("cid"),
                "planVersion": challenge.get("plan_version"),
                "probeIds": challenge.get("probe_ids"),
                "token": token_decoded,
            }
        except Exception:
            pass
    for c in cookies:
        if c.get("name") == "_waf_verification_proof":
            value = c.get("value") or ""
            if "~" in value:
                token_part, payload_part = value.split("~", 1)
                payload = _b64url_decode(payload_part)
                token = _b64url_decode(token_part)
                base: Any = None
                results: Any = None
                if isinstance(payload, list) and len(payload) >= 1:
                    base = payload[0]
                    results = payload[1] if len(payload) > 1 else None
                result["proof"] = {
                    "cookie": "_waf_verification_proof",
                    "token": token,
                    "base": base,
                    "results": results,
                }
                result["baseLabels"] = WAF_BASE_LABELS
                probe_ids = None
                if isinstance(token, dict):
                    probe_ids = (token.get("p") or {}).get("pi")
                if isinstance(probe_ids, list):
                    result["probeIds"] = probe_ids
                    result["probeLabels"] = {str(pid): WAF_PROBE_LABELS.get(pid, "") for pid in probe_ids}
            else:
                result["proof"] = {"cookie": "_waf_verification_proof", "rawLength": len(value)}
            break
    return result or None


def _launch_browser(p: Any, headed: bool) -> Any:
    args = ["--no-first-run", "--no-default-browser-check"]
    try:
        return p.chromium.launch(channel="chrome", headless=not headed, args=args)
    except Exception:
        return p.chromium.launch(headless=not headed, args=args)


def probe_url(url: str, headed: bool = False, wait_ms: int = 5000, timeout_ms: int = 45000) -> dict[str, Any]:
    """Open `url` in a real browser and return a JSON-serializable probe report."""
    from playwright.sync_api import sync_playwright  # imported lazily so --help works without playwright

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL 必须以 http:// 或 https:// 开头")
    wait_ms = max(1000, min(int(wait_ms), 15000))
    started = time.time()
    responses: list[dict[str, Any]] = []
    request_hosts: dict[str, int] = {}

    with sync_playwright() as p:
        browser = _launch_browser(p, headed)
        version = getattr(browser, "version", "") or "140.0.0.0"
        ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/%s Safari/537.36" % version)
        ctx = browser.new_context(
            locale="zh-CN", viewport={"width": 1366, "height": 900},
            user_agent=ua, ignore_https_errors=True,
        )
        page = ctx.new_page()
        page.set_default_timeout(15000)

        def on_request(req: Any) -> None:
            try:
                host = urllib.parse.urlparse(req.url).netloc
                if host:
                    request_hosts[host] = request_hosts.get(host, 0) + 1
            except Exception:
                pass

        def on_response(resp: Any) -> None:
            try:
                headers = resp.headers or {}
                responses.append({
                    "status": resp.status,
                    "url": resp.url,
                    "type": getattr(resp.request, "resource_type", ""),
                    "server": headers.get("server"),
                    "contentType": headers.get("content-type"),
                    "xRequestId": headers.get("x-request-id"),
                    "traceId": headers.get("x-trace-id"),
                })
            except Exception:
                pass

        page.on("request", on_request)
        page.on("response", on_response)

        nav_error = None
        main_status = None
        final_url = url
        initial_html = ""
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            if resp is not None:
                main_status = resp.status
                final_url = page.url or url
                try:
                    text = resp.text()
                    if isinstance(text, str) and len(text) <= 2_000_000:
                        initial_html = text
                except Exception:
                    pass
        except Exception as error:
            nav_error = str(error)
        page.wait_for_timeout(wait_ms)

        title = ""
        try:
            title = page.title()
        except Exception:
            pass
        html = ""
        try:
            html = page.content()
        except Exception as error:
            html = "<!-- page.content failed: %s -->" % error
        final_url = page.url or final_url
        # Initial server HTML often contains the inline WAF/challenge scripts that
        # later remove themselves from the DOM; fall back to the serialized DOM.
        html_for_scan = initial_html if initial_html else html
        extra_dom_html = html if initial_html and html and html != initial_html else ""

        # External script bodies (bounded), using the same browser context/cookies.
        script_urls: list[str] = []
        for item in responses:
            if item.get("type") == "script" and item["url"].startswith(("http://", "https://")):
                if item["url"] not in script_urls:
                    script_urls.append(item["url"])
        script_urls = script_urls[:12]
        external_scripts: list[dict[str, Any]] = []
        combined_parts = [html_for_scan]
        if extra_dom_html:
            combined_parts.append(extra_dom_html)
        for surl in script_urls:
            entry: dict[str, Any] = {"url": surl, "fetched": False, "bytes": 0, "error": None}
            try:
                r = ctx.request.get(surl, timeout=7000)
                if r.ok:
                    text = r.text()
                    if len(text) > 900_000:
                        text = text[:900_000]
                    entry["fetched"] = True
                    entry["bytes"] = len(text)
                    combined_parts.append(text)
                else:
                    entry["error"] = "HTTP %d" % r.status
            except Exception as error:
                entry["error"] = str(error)[:160]
            external_scripts.append(entry)
        combined = "\n".join(combined_parts)

        # Inline scripts metadata (contents already live in html; save previews only).
        inline_scripts: list[dict[str, Any]] = []
        try:
            inline_texts = page.evaluate(
                "() => Array.from(document.scripts).filter(s => !s.src).map(s => s.textContent || '')"
            )
            for i, text in enumerate(inline_texts):
                inline_scripts.append({
                    "index": i, "length": len(text),
                    "preview": re.sub(r"\s+", " ", text)[:140],
                })
        except Exception:
            pass

        # Run env_audit.js inside the probed page (via evaluate so page CSP does not block it).
        env_audit: dict[str, Any]
        try:
            source = ENV_AUDIT_JS.read_text(encoding="utf-8")
            page.evaluate("() => {\n" + source + "\n}")
            audit_raw = page.evaluate("() => window.__fpCollectEnvAudit ? window.__fpCollectEnvAudit() : null")
            if isinstance(audit_raw, dict):
                summary = audit_raw.get("summary") or {}
                env_audit = {
                    "available": bool(audit_raw.get("available")),
                    "summary": {
                        "propertyCount": summary.get("propertyCount"),
                        "functionCount": summary.get("functionCount"),
                        "nativeFunctions": summary.get("nativeFunctions"),
                        "prototypeCount": summary.get("prototypeCount"),
                        "collectionCount": summary.get("collectionCount"),
                        "keySetCount": summary.get("keySetCount"),
                        "checkCount": summary.get("checkCount"),
                        "realmCheckCount": summary.get("realmCheckCount"),
                        "anomalyCount": summary.get("anomalyCount"),
                        "missingPropertyCount": summary.get("missingPropertyCount"),
                        "anomalies": (summary.get("anomalies") or [])[:12],
                    },
                    "missingProperties": audit_raw.get("missingProperties") or [],
                }
            else:
                env_audit = {"available": False, "reason": "env_audit.js 未返回结果"}
        except Exception as error:
            env_audit = {"available": False, "reason": str(error)[:200]}

        raw_cookies: list[dict[str, Any]] = []
        try:
            raw_cookies = ctx.cookies()
        except Exception:
            raw_cookies = []
        cookies: list[dict[str, Any]] = []
        for c in raw_cookies:
            value = c.get("value") or ""
            item: dict[str, Any] = {
                "name": c.get("name"), "domain": c.get("domain"), "path": c.get("path"),
                "httpOnly": c.get("httpOnly"), "secure": c.get("secure"),
                "sameSite": c.get("sameSite"), "valueLength": len(value),
            }
            if CHALLENGE_COOKIE_RE.search(c.get("name") or ""):
                item["valuePreview"] = value[:18] + ("…" if len(value) > 18 else "")
            cookies.append(item)

        browser.close()

    # Vendor hints (include cookie names so WAF cookies like _abck / _waf_verification_proof count)
    cookie_names_text = " ".join(str(c.get("name") or "") for c in cookies)
    combined_for_vendor = combined + "\n" + cookie_names_text
    vendor_hits: list[dict[str, Any]] = []
    for vendor in VENDORS:
        try:
            matches = list(re.finditer(vendor["regex"], combined_for_vendor, re.I))
        except re.error:
            matches = []
        if matches:
            evidence = []
            for m in matches[:3]:
                snippet = _snippet(combined_for_vendor, m.start(), m.end())
                if snippet not in evidence:
                    evidence.append(snippet)
            vendor_hits.append({
                "id": vendor["id"], "name": vendor["name"],
                "count": len(matches), "evidence": evidence,
            })

    # Keyword hints (html vs external scripts separately)
    html_only = html_for_scan
    scripts_only = "\n".join(combined_parts[2:]) if extra_dom_html else "\n".join(combined_parts[1:])
    keyword_hits: list[dict[str, Any]] = []
    for category, term, pattern in KEYWORD_RULES:
        try:
            rx = re.compile(pattern, re.I)
        except re.error:
            continue
        html_matches = list(rx.finditer(html_only))
        script_matches = list(rx.finditer(scripts_only)) if scripts_only else []
        total = len(html_matches) + len(script_matches)
        if total == 0:
            continue
        first = html_matches[0] if html_matches else script_matches[0]
        source_text = html_only if html_matches else scripts_only
        sources = []
        if html_matches:
            sources.append("html")
        if script_matches:
            sources.append("scripts")
        keyword_hits.append({
            "category": category, "term": term, "count": total,
            "inHtml": len(html_matches), "inScripts": len(script_matches),
            "sources": sources, "sample": _snippet(source_text, first.start(), first.end()),
        })
    keyword_hits.sort(key=lambda x: (-x["count"], x["category"], x["term"]))

    main_resp = next((r for r in responses if r["url"].split("?")[0] == final_url.split("?")[0]), None)
    if main_resp is None and responses:
        main_resp = responses[0]
    headers = {
        "server": (main_resp or {}).get("server"),
        "contentType": (main_resp or {}).get("contentType"),
        "xRequestId": (main_resp or {}).get("xRequestId"),
        "traceId": (main_resp or {}).get("traceId"),
    }

    block_hint = BLOCK_HINT_RE.search(html_only)
    blocked_page = bool((main_status or 0) >= 400)
    body_text = ""
    if blocked_page or block_hint:
        try:
            snippet = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>|<[^>]+>", " ", html_only)
            body_text = re.sub(r"\s+", " ", snippet).strip()[:240]
        except Exception:
            body_text = ""

    waf_artifacts = decode_waf_artifacts(html_only, raw_cookies)

    return {
        "ok": True,
        "url": url,
        "finalUrl": final_url,
        "status": main_status,
        "title": title,
        "headers": headers,
        "blockedPage": blocked_page,
        "blockText": body_text,
        "navigationError": nav_error,
        "durationMs": int((time.time() - started) * 1000),
        "headed": headed,
        "vendors": vendor_hits,
        "keywords": keyword_hits,
        "cookies": cookies,
        "scripts": {
            "inlineCount": len(inline_scripts),
            "inline": inline_scripts[:12],
            "external": external_scripts,
        },
        "hosts": [{"host": h, "count": c} for h, c in sorted(request_hosts.items(), key=lambda kv: -kv[1])[:20]],
        "envAudit": env_audit,
        "waf": waf_artifacts,
    }


# ---------------------------------------------------------------------------
# HTTP service mode (static files + /api/probe + /api/health)
# ---------------------------------------------------------------------------

PROBE_LOCK = threading.Lock()


class _ProbeHandler(SimpleHTTPRequestHandler):
    server_version = "SiteEnvProbe/1.0"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(REPO_ROOT), **kwargs)

    def guess_type(self, path: str) -> str:
        if path.endswith(".js"):
            return "text/javascript; charset=utf-8"
        if path.endswith(".json"):
            return "application/json; charset=utf-8"
        return super().guess_type(path)

    def end_headers(self) -> None:
        if self.path.startswith("/api/"):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        if self.path.startswith("/api/"):
            self.send_response(204)
            self.end_headers()
        else:
            self.send_error(404)

    def do_GET(self) -> None:
        if self.path.startswith("/api/health"):
            self._send_json(200, {
                "ok": True, "name": "site-env-probe", "version": 1,
                "repo": str(REPO_ROOT),
                "hint": "POST /api/probe {\"url\":\"https://...\",\"headed\":false}",
            })
            return
        if self.path.split("?")[0] == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        super().do_GET()

    def do_POST(self) -> None:
        if not self.path.startswith("/api/probe"):
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 65536:
                raise ValueError("请求体为空或过大")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            url = str(payload.get("url") or "").strip()
            if not url:
                raise ValueError("缺少 url")
            headed = bool(payload.get("headed"))
            wait_ms = int(payload.get("waitMs") or 5000)
            timeout_ms = int(payload.get("timeoutMs") or 45000)
        except Exception as error:
            self._send_json(400, {"ok": False, "error": str(error)})
            return
        try:
            with PROBE_LOCK:
                result = probe_url(url, headed=headed, wait_ms=wait_ms, timeout_ms=timeout_ms)
            self._send_json(200, result)
        except ValueError as error:
            self._send_json(400, {"ok": False, "error": str(error)})
        except Exception as error:
            self._send_json(500, {"ok": False, "error": str(error)[:400]})

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep console concise: only log API calls.
        try:
            if self.path.startswith("/api/"):
                sys.stderr.write("[site-env-probe] %s %s\n" % (self.command, self.path))
        except Exception:
            pass


def serve(host: str, port: int) -> None:
    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer((host, port), _ProbeHandler)
    print("site-env-probe service: http://%s:%d" % (host, port))
    print("web ui:   http://%s:%d/test_fp.html  -> 站点环境检测" % (host, port))
    print("api:      GET  /api/health")
    print("          POST /api/probe  {\"url\":\"https://...\", \"headed\":false}")
    print("Ctrl+C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe a URL for browser-environment checks.")
    parser.add_argument("url", nargs="?", help="目标 URL（http/https）；--serve 模式下可省略")
    parser.add_argument("--serve", action="store_true", help="启动本地探针服务（静态页 + API，默认 127.0.0.1:8799）")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8799)
    parser.add_argument("--headed", action="store_true", help="显示浏览器窗口（默认 headless + 普通 UA）")
    parser.add_argument("--wait", type=int, default=5, help="页面加载后等待秒数（默认 5）")
    parser.add_argument("--timeout", type=int, default=45, help="导航超时秒数（默认 45）")
    parser.add_argument("--out", default="", help="把结果 JSON 写入指定目录（probe.json）")
    args = parser.parse_args()

    if args.serve:
        serve(args.host, args.port)
        return 0
    if not args.url:
        parser.error("需要 URL，或使用 --serve")
    result = probe_url(args.url, headed=args.headed, wait_ms=args.wait * 1000, timeout_ms=args.timeout * 1000)
    if args.out:
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "probe.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print("saved: %s" % (out_dir / "probe.json"))
    print("status=%s final=%s title=%s blocked=%s duration=%dms" % (
        result.get("status"), result.get("finalUrl"), result.get("title"),
        result.get("blockedPage"), result.get("durationMs")))
    if result.get("vendors"):
        print("vendors:", "; ".join("%s(%d)" % (v["name"], v["count"]) for v in result["vendors"]))
    print("keywords:", "; ".join("%s:%s×%d" % (k["category"], k["term"], k["count"]) for k in result["keywords"][:16]))
    if result.get("waf"):
        print("waf:", "challenge" if result["waf"].get("challenge") else "", "proof" if result["waf"].get("proof") else "")
    ea = (result.get("envAudit") or {}).get("summary") or {}
    print("envAudit: available=%s props=%s funcs=%s anomalies=%s" % (
        (result.get("envAudit") or {}).get("available"), ea.get("propertyCount"),
        ea.get("functionCount"), ea.get("anomalyCount")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
