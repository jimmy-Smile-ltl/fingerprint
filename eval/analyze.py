"""Rules and scoring for the external fingerprint evaluation harness.

Input: run files produced by collector.py (``report`` = window._lastReport).
Output: findings (pass/warn/fail/na) -> diagnostic axes:

  completeness : share of the 18 supplemental collectors that returned data
  stability    : repeated runs of one profile agree on the curated fields
  consistency  : cross-signal rules (UA / platform / CH / WebGL / fonts / ...)
  stealth      : automation flags, patched natives, farbling, blocked WebGL debug info
  isolation    : profiles of the same group produce distinct visitorIds

All checks are read-only and conservative: weak or ambiguous signals are
``warn`` or ``na``, never ``fail``. Axis scores are diagnostics, not a grade.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re

from targets import public_target

CORE_COMPONENT_KEYS = (
    "canvas", "webglBasic", "webglAdvanced", "audio", "fonts", "hardware", "timezone",
)
SUPPLEMENTAL_KEYS = (
    "clientHints", "webgl2", "webgpu", "webrtc", "mediaDevices", "speech",
    "permissionsStorage", "batterySensors", "codecsDrm", "cssDom", "jsEngine",
    "automation", "plugins", "fontsExpanded", "canvasExtra", "envDetails",
    "contentBlockers", "tamper", "crossRealm", "uaTraits", "ipLocale", "wafChallenge", "envAudit",
)

UA_CHROME = re.compile(r"Chrome/(\d+)")
UA_EDGE = re.compile(r"Edg(?:e|A|iOS)?/(\d+)")
UA_FIREFOX = re.compile(r"Firefox/(\d+)")
UA_SAFARI_VERSION = re.compile(r"Version/(\d+)")
SOFTWARE_RENDERER = re.compile(r"SwiftShader|llvmpipe|Software|Basic Render", re.I)

OS_FONT_MARKERS = {
    "windows": ("Microsoft YaHei", "Segoe UI", "Consolas", "Calibri", "SimSun", "Yu Gothic"),
    "macos": ("Helvetica Neue", "Menlo", "Monaco", "Lucida Grande", "Geneva", "Optima", "Futura", "Avenir"),
    "linux": ("DejaVu Sans", "Liberation Sans", "Noto Sans", "Ubuntu", "Cantarell", "Fira Sans"),
}


# ---------------------------------------------------------------------------
# Validation / normalization
# ---------------------------------------------------------------------------

def validate_report(report):
    """Return (ok, status, issues). status is 'ok' | 'partial' | 'failed'."""
    if not isinstance(report, dict):
        return False, "failed", ["report is not a JSON object"]
    issues = []
    visitor_id = report.get("visitorId")
    if not isinstance(visitor_id, str) or not re.fullmatch(r"[0-9a-f]{32}", visitor_id or ""):
        issues.append("missing or invalid visitorId")
    components = report.get("components")
    if not isinstance(components, dict):
        issues.append("missing components")
    else:
        for key in CORE_COMPONENT_KEYS:
            if components.get(key) is None:
                issues.append("missing component: " + key)
    if issues:
        return False, "failed", issues
    supplemental = report.get("supplemental")
    if not isinstance(supplemental, dict):
        return True, "partial", ["missing supplemental"]
    missing = [key for key in SUPPLEMENTAL_KEYS if not isinstance(supplemental.get(key), dict)]
    if missing:
        return True, "partial", ["missing supplemental: " + ", ".join(missing)]
    return True, "ok", []


def derive_browser_version(report):
    """Best-effort browser version string from a report (used for manual imports)."""
    if not isinstance(report, dict):
        return ""
    try:
        ch = ((report.get("supplemental") or {}).get("clientHints") or {})
        if ch.get("uaFullVersion"):
            return str(ch["uaFullVersion"])
        ua = ((report.get("env") or {}).get("userAgent") or "")
        match = re.search(r"(?:Chrome|Chromium|Firefox|Version)/([\d.]+)", ua)
        if match:
            return match.group(1)
    except Exception:
        pass
    return ""


def gpu_family(text):
    """Coarse GPU vendor family from a renderer/adapter string."""
    value = str(text or "").lower()
    if not value:
        return None
    families = (
        ("nvidia", r"nvidia|geforce|quadro|rtx|gtx"),
        ("amd", r"\bamd\b|radeon|\bati\b"),
        ("intel", r"intel|iris|uhd graphics|hd graphics"),
        ("apple", r"apple|metal|\bm1\b|\bm2\b|\bm3\b|\bm4\b"),
        ("microsoft", r"microsoft basic render|basic render"),
        ("qualcomm", r"qualcomm|adreno"),
        ("arm", r"mali|\barm\b"),
        ("google", r"swiftshader|google inc"),
    )
    for name, pattern in families:
        if re.search(pattern, value):
            return name
    return None


def parse_webgl_basic(text):
    """Parse the 'k:v|k:v' webglBasic string into a dict."""
    out = {}
    if not isinstance(text, str):
        return out
    for part in text.split("|"):
        if ":" not in part:
            continue
        key, value = part.split(":", 1)
        out[key.strip()] = value.strip()
    return out


def normalize_report(report):
    """Flatten window._lastReport into the fields the rules and summary need."""
    report = report or {}
    comps = report.get("components") or {}
    supp = report.get("supplemental") or {}
    env = report.get("env") or {}
    canvas = comps.get("canvas") or {}
    audio = comps.get("audio") or {}
    hardware = comps.get("hardware") or {}
    timezone = comps.get("timezone") or {}
    inter = comps.get("webglInterception") or {}
    gl = parse_webgl_basic(comps.get("webglBasic"))
    ch = supp.get("clientHints") or {}
    supp_js = supp.get("jsEngine") or {}
    intl = supp_js.get("intl") or {}
    env_details = supp.get("envDetails") or {}
    screen = env.get("screen") or env_details.get("screen") or {}
    return {
        "visitorId": report.get("visitorId") or "",
        "version": report.get("version") or "",
        "envPresent": isinstance(report.get("env"), dict),
        "ua": env.get("userAgent") or "",
        "platform": env.get("platform") or hardware.get("platform") or "",
        "hardwarePlatform": hardware.get("platform") or "",
        "language": env.get("language") or timezone.get("language") or "",
        "languages": env.get("languages") or timezone.get("languages") or [],
        "webdriverEnv": env.get("webdriver"),
        "timeZone": env.get("timeZone") or timezone.get("timezone") or intl.get("timeZone") or "",
        "timezoneOffset": env.get("timezoneOffset") if env.get("timezoneOffset") is not None else timezone.get("timezoneOffset"),
        "intlOffset": env.get("intlOffset"),
        "screen": screen,
        "window": env.get("window") or {},
        "dpr": env.get("devicePixelRatio"),
        "canvasHash": canvas.get("hash") or "",
        "webglBasic": comps.get("webglBasic") or "",
        "webgl": gl,
        "webglAdvanced": comps.get("webglAdvanced") or "",
        "audioHash": audio.get("hash") or "",
        "fonts": comps.get("fonts") or "",
        "hardware": hardware,
        "timezone": timezone,
        "farbling": comps.get("farblingDetected"),
        "webglInterception": inter,
        "uaReduction": comps.get("uaReduction") or {},
        "ch": ch,
        "auto": supp.get("automation") or {},
        "tamper": supp.get("tamper") or {},
        "envDetails": env_details,
        "fontsExpanded": supp.get("fontsExpanded") or {},
        "speech": supp.get("speech") or {},
        "plugins": supp.get("plugins") or {},
        "webrtc": supp.get("webrtc") or {},
        "webgpu": supp.get("webgpu") or {},
        "webgl2": supp.get("webgl2") or {},
        "intl": intl,
        "canvasExtra": supp.get("canvasExtra") or {},
        "crossRealm": supp.get("crossRealm") or {},
        "uaTraits": supp.get("uaTraits") or {},
        "ipLocale": supp.get("ipLocale") or {},
        "wafChallenge": supp.get("wafChallenge") or {},
        "envAudit": supp.get("envAudit") or {},
        "supplemental": supp,
    }


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _finding(fid, status, axis, title, detail=""):
    return {"id": fid, "status": status, "axis": axis, "title": title, "detail": str(detail or "")}


def _as_list(value):
    return value if isinstance(value, list) else []


def _vantage_field(ip_loc, vantage, field):
    """Read a field from ipLocale.vantages.<vantage> without assuming shape."""
    if not isinstance(ip_loc, dict):
        return None
    vantages = ip_loc.get("vantages")
    if not isinstance(vantages, dict):
        return None
    item = vantages.get(vantage)
    if not isinstance(item, dict):
        return None
    return item.get(field)


def _to_int(value):
    try:
        if isinstance(value, bool) or value is None:
            return None
        return int(value)
    except Exception:
        return None


def _to_float(value):
    try:
        if isinstance(value, bool) or value is None:
            return None
        return float(value)
    except Exception:
        return None


def primary_subtag(tag):
    return str(tag or "").split("-")[0].strip().lower()


def detect_ua_os(ua):
    if not ua:
        return None
    if re.search(r"Windows NT", ua):
        return "windows"
    if re.search(r"Android", ua):
        return "android"
    if re.search(r"(iPhone|iPad|iPod)", ua):
        return "ios"
    if re.search(r"Macintosh|Mac OS X", ua):
        return "macos"
    if re.search(r"CrOS", ua):
        return "chromeos"
    if re.search(r"Linux", ua):
        return "linux"
    return None


def platform_to_os(platform):
    if not platform:
        return None
    value = str(platform).strip().lower()
    if value.startswith("win"):
        return "windows"
    if value.startswith("mac"):
        return "macos"
    if value in ("iphone", "ipad", "ipod"):
        return "ios"
    if value.startswith("linux"):
        return "linux"
    return None


def ch_platform_to_os(platform):
    if not platform:
        return None
    value = str(platform).strip().lower()
    return {
        "windows": "windows",
        "macos": "macos",
        "android": "android",
        "chrome os": "chromeos",
        "chromeos": "chromeos",
        "linux": "linux",
        "ios": "ios",
    }.get(value)


def platform_os_matches(ua_os, plat_os):
    if ua_os is None or plat_os is None:
        return None
    if ua_os == plat_os:
        return True
    if ua_os in ("android", "chromeos") and plat_os == "linux":
        return True
    return False


def parse_brands(brands):
    """brands is 'Google Chrome/158, Chromium/158, ...' (string) or a list."""
    out = {}
    if isinstance(brands, list):
        items = brands
    elif isinstance(brands, str):
        items = [item.strip() for item in brands.split(",") if item.strip()]
    else:
        return out
    for item in items:
        if "/" in item:
            name, version = item.rsplit("/", 1)
            out[name.strip()] = version.strip()
    return out


def _zoneinfo_offset(tz_name):
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        offset = datetime.now(ZoneInfo(tz_name)).utcoffset()
        return int(offset.total_seconds() // 60) if offset is not None else None
    except Exception:
        return None


def is_public_ip(address):
    if not address or not isinstance(address, str):
        return False
    text = address.strip().split("%", 1)[0]
    if text.endswith(".local"):
        return False
    try:
        return ipaddress.ip_address(text).is_global
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

def run_rules(sig):
    """Run all consistency / stealth rules on one normalized report."""
    findings = []
    ua = sig["ua"] or ""
    ua_os = detect_ua_os(ua)
    ch = sig["ch"] or {}
    ch_ok = bool(ch.get("available"))
    ch_platform = ch.get("platform") if ch_ok else None

    if not sig.get("envPresent"):
        findings.append(_finding("env-snapshot", "warn", "consistency", "env 快照",
                                 "报告没有 env（userAgent / platform / screen），依赖 UA 的规则为不适用"
                                 "（旧版报告或手动导入的旧 JSON）"))
    else:
        findings.append(_finding("env-snapshot", "pass", "consistency", "env 快照",
                                 "包含 UA / platform / 屏幕信息"))

    # 1. UA <-> navigator.platform
    plat = sig["platform"]
    plat_os = platform_to_os(plat)
    if ua_os and plat_os:
        matched = platform_os_matches(ua_os, plat_os)
        findings.append(_finding(
            "ua-platform", "pass" if matched else "fail", "consistency",
            "UA vs navigator.platform", "UA=%s / platform=%s" % (ua_os, plat),
        ))
    elif not ua or not plat:
        findings.append(_finding(
            "ua-platform", "na", "consistency", "UA vs navigator.platform",
            "缺少 UA 或 navigator.platform（旧报告没有 env 快照）" if not ua else "无法识别 navigator.platform",
        ))
    else:
        findings.append(_finding("ua-platform", "na", "consistency", "UA vs navigator.platform",
                                 "无法从 UA 判断平台"))

    # 2-4. Client Hints
    if not ch_ok:
        ua_is_chromium_ua = bool(re.search(r"Chrome/|Chromium/|Edg/", ua))
        findings.append(_finding(
            "ua-ch-platform", "warn" if ua_is_chromium_ua else "na", "consistency",
            "UA vs Client Hints 平台",
            "UA 是 Chromium 但 Client Hints 不可用" if ua_is_chromium_ua else "Client Hints 不可用（Firefox/Safari 正常现象）",
        ))
        findings.append(_finding("ua-ch-family", "na", "consistency", "UA vs Client Hints 品牌", "Client Hints 不可用"))
        findings.append(_finding("ua-ch-version", "na", "consistency", "UA 主版本 vs Client Hints 版本", "Client Hints 不可用"))
    else:
        ch_os = ch_platform_to_os(ch_platform)
        if ua_os and ch_os:
            findings.append(_finding(
                "ua-ch-platform", "pass" if ua_os == ch_os else "fail", "consistency",
                "UA vs Client Hints 平台", "UA=%s / CH=%s" % (ua_os, ch_platform),
            ))
        else:
            findings.append(_finding("ua-ch-platform", "na", "consistency", "UA vs Client Hints 平台",
                                     "CH=%s" % (ch_platform or "空")))

        brands = parse_brands(ch.get("brands"))
        brand_text = " ".join(brands.keys()).lower()
        has_edge_brand = "microsoft edge" in brand_text
        has_chrome_brand = ("google chrome" in brand_text) or ("chromium" in brand_text)
        ua_is_edge = bool(re.search(r"Edg(?:e|A|iOS)?/", ua))
        ua_is_chromium = bool(re.search(r"Chrome/|Chromium/", ua)) and not re.search(r"Firefox/", ua)
        if ua and not ua_is_chromium:
            if has_chrome_brand or has_edge_brand:
                findings.append(_finding(
                    "ua-ch-family", "fail", "consistency", "UA vs Client Hints 品牌",
                    "UA 不是 Chromium（Firefox/Safari）却带 Chromium 品牌 CH: %s" % ch.get("brands"),
                ))
            else:
                findings.append(_finding("ua-ch-family", "na", "consistency", "UA vs Client Hints 品牌",
                                         "UA 不是 Chromium，CH 品牌也无从判断"))
        elif ua_is_edge and not has_edge_brand:
            findings.append(_finding("ua-ch-family", "fail", "consistency", "UA vs Client Hints 品牌",
                                     "UA 是 Edge，但 CH brands 无 Microsoft Edge: %s" % ch.get("brands")))
        elif (not ua_is_edge) and ua_is_chromium and has_edge_brand:
            findings.append(_finding("ua-ch-family", "fail", "consistency", "UA vs Client Hints 品牌",
                                     "UA 是 Chrome/Chromium，但 CH brands 是 Edge: %s" % ch.get("brands")))
        elif ua_is_chromium and not (has_chrome_brand or has_edge_brand):
            findings.append(_finding("ua-ch-family", "fail", "consistency", "UA vs Client Hints 品牌",
                                     "UA 是 Chromium，但 CH brands 无 Chrome/Chromium: %s" % ch.get("brands")))
        elif ua_is_chromium:
            findings.append(_finding("ua-ch-family", "pass", "consistency", "UA vs Client Hints 品牌",
                                     str(ch.get("brands") or "")))
        else:
            findings.append(_finding("ua-ch-family", "na", "consistency", "UA vs Client Hints 品牌", "无法判断"))

        ua_major = None
        match = UA_EDGE.search(ua) if ua_is_edge else UA_CHROME.search(ua)
        if match:
            ua_major = _to_int(match.group(1))
        full = str(ch.get("uaFullVersion") or "")
        full_match = re.match(r"(\d+)", full)
        ch_major = _to_int(full_match.group(1)) if full_match else None
        brand_major = None
        for name in ("Microsoft Edge", "Google Chrome", "Chromium"):
            if name in brands and re.match(r"\d+", str(brands[name])):
                brand_major = _to_int(re.match(r"(\d+)", str(brands[name])).group(1))
                break
        if ua_major is None:
            findings.append(_finding("ua-ch-version", "na", "consistency", "UA 主版本 vs Client Hints 版本",
                                     "UA 里没有可比较的 Chrome/Edg 主版本"))
        else:
            versions = [v for v in (ch_major, brand_major) if v is not None]
            if not versions:
                findings.append(_finding("ua-ch-version", "na", "consistency", "UA 主版本 vs Client Hints 版本",
                                         "CH 没有 uaFullVersion / brands 版本"))
            elif all(v == ua_major for v in versions):
                findings.append(_finding("ua-ch-version", "pass", "consistency", "UA 主版本 vs Client Hints 版本",
                                         "UA 主版本 %d / CH %s" % (ua_major, full or brand_major)))
            else:
                findings.append(_finding(
                    "ua-ch-version", "fail", "consistency", "UA 主版本 vs Client Hints 版本",
                    "UA 主版本 %d / CH uaFullVersion=%s / brands=%s" % (ua_major, full or "-", ch.get("brands")),
                ))

    # 5. language vs languages[0]
    language = sig["language"]
    languages = [str(x) for x in _as_list(sig["languages"]) if x]
    if language and languages:
        if str(language) == languages[0]:
            findings.append(_finding("language-languages", "pass", "consistency",
                                     "navigator.language vs languages[0]", str(language)))
        elif primary_subtag(language) == primary_subtag(languages[0]):
            findings.append(_finding("language-languages", "warn", "consistency",
                                     "navigator.language vs languages[0]",
                                     "仅地区/文字不同: %s vs %s" % (language, languages[0])))
        else:
            findings.append(_finding("language-languages", "fail", "consistency",
                                     "navigator.language vs languages[0]",
                                     "%s vs %s" % (language, languages[0])))
    else:
        findings.append(_finding("language-languages", "na", "consistency",
                                 "navigator.language vs languages[0]", "缺少语言字段"))

    # 6. Intl locale vs language
    intl_locale = (sig["intl"] or {}).get("locale")
    if language and intl_locale:
        same = primary_subtag(language) == primary_subtag(intl_locale)
        findings.append(_finding(
            "intl-locale", "pass" if same else "warn", "consistency",
            "Intl locale vs navigator.language",
            "language=%s / Intl=%s" % (language, intl_locale),
        ))
    else:
        findings.append(_finding("intl-locale", "na", "consistency", "Intl locale vs navigator.language",
                                 "缺少 Intl locale"))

    # 7. timezone offset vs UTC offset
    tz_offset = _to_int(sig["timezoneOffset"])
    intl_offset = _to_int(sig["intlOffset"])
    if tz_offset is None:
        findings.append(_finding("timezone-offset", "na", "consistency", "时区偏移 vs UTC 偏移", "缺少 timezoneOffset"))
    else:
        expected = intl_offset
        source = "Intl"
        if expected is None and sig["timeZone"]:
            expected = _zoneinfo_offset(sig["timeZone"])
            source = "zoneinfo"
        if expected is None:
            findings.append(_finding("timezone-offset", "na", "consistency", "时区偏移 vs UTC 偏移",
                                     "无法计算该时区的当前偏移"))
        else:
            actual = -tz_offset
            findings.append(_finding(
                "timezone-offset", "pass" if actual == expected else "fail", "consistency",
                "时区偏移 vs UTC 偏移",
                "%s: Date 偏移 %d min / %s 偏移 %d min" % (sig["timeZone"] or "-", actual, source, expected),
            ))

    # 8. timezone component vs Intl timeZone
    tz_component = (sig["timezone"] or {}).get("timezone")
    intl_tz = (sig["intl"] or {}).get("timeZone")
    if tz_component and intl_tz:
        findings.append(_finding(
            "timezone-intl", "pass" if str(tz_component) == str(intl_tz) else "warn", "consistency",
            "时区组件 vs Intl 时区", "timezone=%s / Intl=%s" % (tz_component, intl_tz),
        ))
    else:
        findings.append(_finding("timezone-intl", "na", "consistency", "时区组件 vs Intl 时区", "缺少时区字段"))

    # 9. screen geometry
    screen = sig["screen"] or {}
    width, height = _to_float(screen.get("width")), _to_float(screen.get("height"))
    avail_w, avail_h = _to_float(screen.get("availWidth")), _to_float(screen.get("availHeight"))
    if None not in (width, height, avail_w, avail_h) and width > 0 and height > 0:
        bad = avail_w > width or avail_h > height or avail_w <= 0 or avail_h <= 0
        findings.append(_finding(
            "screen-geometry", "fail" if bad else "pass", "consistency", "屏幕可用区域 vs 分辨率",
            "%sx%s / %sx%s" % (avail_w, avail_h, width, height),
        ))
    else:
        findings.append(_finding("screen-geometry", "na", "consistency", "屏幕可用区域 vs 分辨率", "缺少屏幕字段"))

    # 10. devicePixelRatio
    dpr = _to_float(sig["dpr"])
    if dpr is None:
        findings.append(_finding("dpr", "na", "consistency", "devicePixelRatio", "缺少 DPR"))
    elif dpr <= 0:
        findings.append(_finding("dpr", "fail", "consistency", "devicePixelRatio", "非正 DPR: %s" % dpr))
    elif dpr < 0.5 or dpr > 4:
        findings.append(_finding("dpr", "warn", "consistency", "devicePixelRatio", "不常见 DPR: %s" % dpr))
    else:
        findings.append(_finding("dpr", "pass", "consistency", "devicePixelRatio", "%s" % dpr))

    # 11. screen frame edges (display only unless negative)
    edges = (sig["envDetails"] or {}).get("edges") or {}
    edge_values = [edges.get(k) for k in ("top", "left", "right", "bottom")]
    numeric_edges = [_to_float(v) for v in edge_values]
    if any(v is not None for v in numeric_edges):
        negative = any(v is not None and v < 0 for v in numeric_edges)
        findings.append(_finding(
            "screen-edges", "warn" if negative else "pass", "consistency", "屏幕边框 (availTop/Left)",
            "top=%s left=%s right=%s bottom=%s" % tuple(str(v) if v is not None else "-" for v in edge_values),
        ))
    else:
        findings.append(_finding("screen-edges", "na", "consistency", "屏幕边框 (availTop/Left)", "未采集"))

    # 12. Client Hints mobile vs maxTouchPoints
    mobile = ch.get("mobile") if ch_ok else None
    touch = _to_int((sig["hardware"] or {}).get("maxTouchPoints"))
    if mobile is True and touch == 0:
        findings.append(_finding("ch-mobile-touch", "fail", "consistency",
                                 "Client Hints mobile vs maxTouchPoints", "CH mobile=true 但 maxTouchPoints=0"))
    elif mobile is False and touch is not None and touch > 0:
        findings.append(_finding("ch-mobile-touch", "warn", "consistency",
                                 "Client Hints mobile vs maxTouchPoints", "CH mobile=false 但 maxTouchPoints=%d" % touch))
    elif mobile is None or touch is None:
        findings.append(_finding("ch-mobile-touch", "na", "consistency",
                                 "Client Hints mobile vs maxTouchPoints", "缺少 CH mobile 或触点数字段"))
    else:
        findings.append(_finding("ch-mobile-touch", "pass", "consistency",
                                 "Client Hints mobile vs maxTouchPoints", "mobile=%s / touch=%d" % (mobile, touch)))

    # 13. hardware plausibility
    hardware = sig["hardware"] or {}
    cores = _to_int(hardware.get("hardwareConcurrency"))
    if cores is None:
        findings.append(_finding("hardware-cores", "na", "consistency", "hardwareConcurrency", "缺少字段"))
    elif cores < 1 or cores > 256:
        findings.append(_finding("hardware-cores", "warn", "consistency", "hardwareConcurrency",
                                 "不合理的核心数: %s" % cores))
    else:
        findings.append(_finding("hardware-cores", "pass", "consistency", "hardwareConcurrency", str(cores)))

    memory = _to_float(hardware.get("deviceMemory"))
    if memory is None:
        findings.append(_finding("hardware-memory", "na", "consistency", "deviceMemory", "浏览器未提供"))
    elif memory < 0.25 or memory > 32:
        findings.append(_finding("hardware-memory", "warn", "consistency", "deviceMemory",
                                 "不常见的值: %s GB" % memory))
    else:
        findings.append(_finding("hardware-memory", "pass", "consistency", "deviceMemory", "%s GB" % memory))

    # 14. WebGL renderer vs claimed OS
    inter = sig["webglInterception"] or {}
    gl = sig["webgl"] or {}
    renderer_raw = (gl.get("unmaskedRenderer") or gl.get("renderer")
                    or inter.get("unmaskedRenderer") or inter.get("renderer") or "")
    firefox_masked = bool(re.search(r",\s*or similar\s*$", renderer_raw, re.I))
    renderer = re.sub(r",\s*or similar\s*$", "", renderer_raw, flags=re.I).strip()
    if not renderer:
        findings.append(_finding("webgl-os", "na", "consistency", "WebGL 渲染器 vs UA 平台", "WebGL 不可用"))
    elif SOFTWARE_RENDERER.search(renderer):
        findings.append(_finding("webgl-os", "warn", "consistency", "WebGL 渲染器 vs UA 平台",
                                 "软件渲染（无头/虚拟机常见，跳过 OS 判定）: %s" % renderer_raw))
    elif ua_os is None:
        findings.append(_finding("webgl-os", "na", "consistency", "WebGL 渲染器 vs UA 平台", "无法从 UA 判断平台"))
    else:
        text = renderer.lower()
        status, detail = "warn", "渲染器没有明显 OS 线索: %s" % renderer_raw
        if ua_os == "windows":
            if re.search(r"apple|metal|mesa", text):
                status, detail = "fail", "UA=Windows 但渲染器像 macOS/Linux: %s" % renderer_raw
            elif re.search(r"direct3d|d3d11|d3d9|angle|vulkan|opengl", text):
                status, detail = "pass", "Windows 渲染器: %s" % renderer_raw
        elif ua_os == "macos":
            if re.search(r"direct3d|d3d11|d3d9|mesa|llvmpipe", text):
                status, detail = "fail", "UA=macOS 但渲染器像 Windows/Linux: %s" % renderer_raw
            elif re.search(r"apple|metal|angle", text):
                status, detail = "pass", "macOS 渲染器: %s" % renderer_raw
        elif ua_os in ("linux", "android", "chromeos"):
            if re.search(r"direct3d|d3d11|d3d9|apple|metal", text):
                status, detail = "fail", "UA=%s 但渲染器像 Windows/macOS: %s" % (ua_os, renderer_raw)
            elif re.search(r"mesa|vulkan|angle|llvmpipe|opengl|adreno|mali|swiftshader|intel|amd|nvidia|radeon|geforce", text):
                status, detail = "pass", "%s 渲染器: %s" % (ua_os, renderer_raw)
        elif ua_os == "ios":
            if re.search(r"direct3d|d3d11|d3d9", text):
                status, detail = "fail", "UA=iOS 但渲染器像 Windows: %s" % renderer_raw
            elif re.search(r"apple|metal|gpu", text):
                status, detail = "pass", "iOS 渲染器: %s" % renderer_raw
        if status == "warn" and firefox_masked:
            status, detail = "pass", "Firefox 裁剪渲染器（or similar），与 UA 无冲突: %s" % renderer_raw
        findings.append(_finding("webgl-os", status, "consistency", "WebGL 渲染器 vs UA 平台", detail))

    # 14b. GPU cross-check: WebGL renderer vs WebGPU adapter
    webgpu = sig["webgpu"] or {}
    if webgpu.get("available") and webgpu.get("adapter"):
        gpu_blob = " ".join(str(x or "") for x in (webgpu.get("vendor"), webgpu.get("architecture"),
                                                   webgpu.get("device"), webgpu.get("description"))).strip()
        gl_family = gpu_family(renderer_raw)
        wg_family = gpu_family(gpu_blob)
        if gl_family and wg_family and gl_family != wg_family:
            findings.append(_finding("gpu-cross", "warn", "consistency", "WebGL vs WebGPU GPU",
                                     "WebGL=%s / WebGPU=%s" % (gl_family, gpu_blob[:120])))
        elif gl_family and wg_family:
            findings.append(_finding("gpu-cross", "pass", "consistency", "WebGL vs WebGPU GPU",
                                     "厂商一致: %s" % gl_family))
        else:
            findings.append(_finding("gpu-cross", "na", "consistency", "WebGL vs WebGPU GPU",
                                     "WebGPU 信息不足: %s" % (gpu_blob[:80] or "空")))
    else:
        findings.append(_finding("gpu-cross", "na", "consistency", "WebGL vs WebGPU GPU",
                                 "WebGPU adapter 不可用（Firefox/无头常见）"))

    # 15. WebGL debug info
    if inter.get("webglAvailable") is False:
        findings.append(_finding("webgl-debug-info", "na", "stealth", "WebGL debug 信息", "WebGL 不可用"))
    elif inter.get("debugInfoBlocked") is True:
        findings.append(_finding("webgl-debug-info", "warn", "stealth", "WebGL debug 信息",
                                 "WEBGL_debug_renderer_info 被拦截"))
    elif inter.get("debugInfoBlocked") is False:
        findings.append(_finding("webgl-debug-info", "pass", "stealth", "WebGL debug 信息", "可用"))
    else:
        findings.append(_finding("webgl-debug-info", "na", "stealth", "WebGL debug 信息", "未采集"))

    # 16. fonts vs OS
    fonts_expanded = sig["fontsExpanded"] or {}
    installed = fonts_expanded.get("installed") if isinstance(fonts_expanded.get("installed"), list) else None
    if fonts_expanded.get("available") and installed is not None:
        issues = []
        count = _to_int(fonts_expanded.get("installedCount"))
        candidates = _to_int(fonts_expanded.get("candidateCount"))
        if len(installed) == 0:
            issues.append("扩展字体列表为空")
        if count is not None and candidates is not None and count > candidates:
            issues.append("installedCount %d > candidateCount %d" % (count, candidates))
        markers = OS_FONT_MARKERS.get(ua_os or "")
        if installed and markers:
            haystack = " | ".join(str(x).lower() for x in installed)
            if not any(marker.lower() in haystack for marker in markers):
                issues.append("未发现 %s 系统字体特征" % ua_os)
        if issues:
            findings.append(_finding("fonts-os", "warn", "consistency", "字体 vs UA 平台",
                                     "; ".join(issues) + "（已检出 %d 个）" % len(installed)))
        else:
            findings.append(_finding("fonts-os", "pass", "consistency", "字体 vs UA 平台",
                                     "已检出 %d 个 / 候选 %s 个" % (len(installed), candidates if candidates is not None else "-")))
    elif ua_os in ("windows", "macos"):
        csv_fonts = [item for item in str(sig["fonts"] or "").split(",") if item.strip()]
        findings.append(_finding("fonts-os", "warn" if not csv_fonts else "na", "consistency", "字体 vs UA 平台",
                                 "没有扩展字体数据" if not csv_fonts else "扩展字体未采集，核心字体 %d 个" % len(csv_fonts)))
    else:
        findings.append(_finding("fonts-os", "na", "consistency", "字体 vs UA 平台", "不适用该平台"))

    # 17. speech voices
    speech = sig["speech"] or {}
    if speech.get("available") and ua_os in ("windows", "macos"):
        count = _to_int(speech.get("count")) or 0
        if count == 0:
            findings.append(_finding("speech-voices", "warn", "consistency", "语音合成 voices",
                                     "语音列表为空（无头/精简系统常见）"))
        else:
            findings.append(_finding("speech-voices", "pass", "consistency", "语音合成 voices", "%d 个语音" % count))
    else:
        findings.append(_finding("speech-voices", "na", "consistency", "语音合成 voices", "未采集 / 不适用"))

    # 18. tamper self-check
    tamper = sig["tamper"] or {}
    if tamper.get("available"):
        checks = tamper.get("checks") or []
        patched = [c.get("name") for c in checks if c.get("status") == "patched"]
        missing = [c.get("name") for c in checks if c.get("status") in ("missing", "error")]
        structural = tamper.get("structural") or []
        bad_struct = [s.get("name") for s in structural if isinstance(s, dict) and s.get("ok") is False]
        total = _to_int(tamper.get("total")) or len(checks)
        if patched or bad_struct:
            parts = []
            if patched:
                parts.append("被改写: " + ", ".join(str(x) for x in patched))
            if bad_struct:
                parts.append("结构异常: " + ", ".join(str(x) for x in bad_struct))
            findings.append(_finding("tamper", "warn", "stealth", "篡改自检", "; ".join(parts)))
        elif missing:
            findings.append(_finding("tamper", "warn", "stealth", "篡改自检",
                                     "无法探测: " + ", ".join(str(x) for x in missing)))
        else:
            absent = _to_int(tamper.get("absentCount")) or 0
            detail = "%d 个原生函数 / 结构全部正常" % total
            if absent:
                detail += "（另有 %d 项不适用）" % absent
            findings.append(_finding("tamper", "pass", "stealth", "篡改自检", detail))
    else:
        findings.append(_finding("tamper", "na", "stealth", "篡改自检", "未采集"))

    # 19. automation
    auto = sig["auto"] or {}
    if auto.get("available"):
        issues = [str(x) for x in _as_list(auto.get("issues"))]
        warnings = [str(x) for x in _as_list(auto.get("warnings"))]
        if issues:
            findings.append(_finding("automation", "fail", "stealth", "自动化检测",
                                     "强信号: " + ", ".join(issues)))
        elif warnings:
            findings.append(_finding("automation", "warn", "stealth", "自动化检测",
                                     "弱信号: " + ", ".join(warnings)))
        else:
            findings.append(_finding("automation", "pass", "stealth", "自动化检测", "未发现自动化线索"))
    else:
        findings.append(_finding("automation", "na", "stealth", "自动化检测", "未采集"))

    # 20. canvas farbling
    if sig["farbling"] is True:
        findings.append(_finding("canvas-farbling", "warn", "stealth", "Canvas 噪声 (farbling)",
                                 "检测到每次渲染不同的噪声（Brave 等隐私浏览器行为）"))
    elif sig["farbling"] is False:
        findings.append(_finding("canvas-farbling", "pass", "stealth", "Canvas 噪声 (farbling)", "无噪声，渲染稳定"))
    else:
        findings.append(_finding("canvas-farbling", "na", "stealth", "Canvas 噪声 (farbling)", "未采集"))

    # 21. WebRTC public IP exposure
    webrtc = sig["webrtc"] or {}
    candidates = _as_list(webrtc.get("candidates"))
    if webrtc.get("available") and candidates:
        public = []
        for candidate in candidates:
            address = (candidate or {}).get("address")
            if is_public_ip(address):
                public.append(str(address))
        if public:
            findings.append(_finding("webrtc-public-ip", "warn", "stealth", "WebRTC 地址",
                                     "出现公网地址: " + ", ".join(sorted(set(public)))))
        else:
            findings.append(_finding("webrtc-public-ip", "pass", "stealth", "WebRTC 地址",
                                     "无公网地址（%d 个候选）" % len(candidates)))
    else:
        findings.append(_finding("webrtc-public-ip", "na", "stealth", "WebRTC 地址", "未采集 / 无候选"))

    # 22. Cross-realm consistency (iframe / Worker / OffscreenCanvas)
    realm = sig["crossRealm"] or {}
    if realm.get("available"):
        mismatches = _as_list(realm.get("mismatches"))
        identity = [m for m in mismatches if m.get("field") not in ("canvasHash", "offscreenHash", "webglRenderer")]
        render_diffs = [m for m in mismatches if m.get("field") in ("canvasHash", "offscreenHash", "webglRenderer")]
        if identity:
            text = "; ".join("%s·%s: %s ↔ %s" % (m.get("scope"), m.get("field"), m.get("main"), m.get("other"))
                             for m in identity[:6])
            findings.append(_finding("cross-realm", "fail", "consistency", "跨上下文一致性（iframe/Worker）",
                                     "%d 项身份字段与主世界不一致: %s" % (len(identity), text)))
        elif render_diffs:
            text = "; ".join("%s·%s" % (m.get("scope"), m.get("field")) for m in render_diffs[:6])
            if sig.get("farbling") is True:
                findings.append(_finding("cross-realm", "warn", "consistency", "跨上下文一致性（iframe/Worker）",
                                         "仅渲染结果不一致（%s），主世界已检测到 Canvas 噪声，可解释" % text))
            else:
                findings.append(_finding("cross-realm", "fail", "consistency", "跨上下文一致性（iframe/Worker）",
                                         "渲染结果跨上下文不一致且主世界无噪声: %s" % text))
        else:
            findings.append(_finding("cross-realm", "pass", "consistency", "跨上下文一致性（iframe/Worker）",
                                     "%d 项比对一致（iframe / Worker / OffscreenCanvas）" % (_to_int(realm.get("checked")) or 0)))
    else:
        findings.append(_finding("cross-realm", "na", "consistency", "跨上下文一致性（iframe/Worker）",
                                 realm.get("reason") or "未采集"))

    # 23. Proprietary navigator properties vs UA
    traits = sig["uaTraits"] or {}
    if traits.get("available"):
        issues = _as_list(traits.get("issues"))
        bad = [i for i in issues if i.get("level") == "bad"]
        if bad:
            findings.append(_finding("ua-traits", "fail", "consistency", "UA 专有属性",
                                     "; ".join("%s: %s" % (i.get("title"), i.get("detail")) for i in bad[:6])))
        elif issues:
            findings.append(_finding("ua-traits", "warn", "consistency", "UA 专有属性",
                                     "; ".join("%s（%s）" % (i.get("title"), i.get("detail")) for i in issues[:6])))
        else:
            findings.append(_finding("ua-traits", "pass", "consistency", "UA 专有属性",
                                     "vendor / productSub / oscpu / buildID / userAgentData 与 UA 一致"))
    else:
        findings.append(_finding("ua-traits", "na", "consistency", "UA 专有属性", "未采集"))

    # 24. IP geolocation vs timezone / language (optional online check)
    ip = sig["ipLocale"] or {}
    if ip.get("available"):
        tz_match = ip.get("timeZoneMatch")
        tz_detail = "IP %s / 浏览器 %s" % (ip.get("ipTimeZone") or "-", ip.get("browserTimeZone") or "-")
        if tz_match == "exact":
            findings.append(_finding("ip-timezone", "pass", "consistency", "IP 时区 vs 浏览器时区", tz_detail))
        elif tz_match == "offset":
            findings.append(_finding("ip-timezone", "warn", "consistency", "IP 时区 vs 浏览器时区",
                                     tz_detail + "（同 UTC 偏移，时区名不同）"))
        elif tz_match == "mismatch":
            findings.append(_finding("ip-timezone", "warn", "consistency", "IP 时区 vs 浏览器时区",
                                     tz_detail + "（偏移 %s vs %s 分钟）" % (ip.get("ipOffsetMinutes"), ip.get("browserOffsetMinutes"))))
        else:
            findings.append(_finding("ip-timezone", "na", "consistency", "IP 时区 vs 浏览器时区", "无法比较"))
        lang_match = ip.get("languageMatch")
        lang_detail = "IP %s / 浏览器 %s / 期望 %s" % (
            ip.get("countryCode") or "-", ip.get("languagePrimary") or "-",
            "/".join(str(x) for x in _as_list(ip.get("expectedLanguages"))) or "-")
        if lang_match == "match":
            findings.append(_finding("ip-language", "pass", "consistency", "IP 国家 vs 浏览器语言", lang_detail))
        elif lang_match in ("partial", "mismatch"):
            findings.append(_finding("ip-language", "warn", "consistency", "IP 国家 vs 浏览器语言", lang_detail))
        else:
            findings.append(_finding("ip-language", "na", "consistency", "IP 国家 vs 浏览器语言", "无该国家语言表"))
        # 24b. multi-vantage route consistency (ip111.cn style: domestic / overseas / Cloudflare edge)
        route = ip.get("route") if isinstance(ip.get("route"), dict) else {}
        if route:
            pair_label = {"same": "相同", "different": "不同", "family-differs": "地址族不同", "unknown": "—"}
            pairs = ["国内↔海外 " + pair_label.get(route.get("domesticVsOverseas"), "—")]
            if route.get("cloudflareVsDomestic") not in (None, "unknown") or route.get("cloudflareVsOverseas") not in (None, "unknown"):
                pairs.append("CF↔国内 " + pair_label.get(route.get("cloudflareVsDomestic"), "—"))
                pairs.append("CF↔海外 " + pair_label.get(route.get("cloudflareVsOverseas"), "—"))
            detail = "国内 %s / 海外 %s / CF %s（%s）" % (
                _vantage_field(ip, "domestic", "ipMasked") or "-",
                _vantage_field(ip, "overseas", "ipMasked") or "-",
                _vantage_field(ip, "cloudflare", "ipMasked") or "-",
                "；".join(pairs))
            consistent = route.get("routeConsistent")
            if consistent is False:
                findings.append(_finding("ip-route", "warn", "consistency", "出口 IP 多视点一致性",
                                         "分流/代理规则导致不同视点看到不同 IP: " + detail))
            elif consistent is True:
                findings.append(_finding("ip-route", "pass", "consistency", "出口 IP 多视点一致性",
                                         "各视点看到同一出口 IP: " + detail))
            else:
                findings.append(_finding("ip-route", "na", "consistency", "出口 IP 多视点一致性",
                                         "可用视点不足: " + detail))
        else:
            findings.append(_finding("ip-route", "na", "consistency", "出口 IP 多视点一致性", "旧报告未采集多视点数据"))
    else:
        reason = ip.get("reason") or "未采集"
        findings.append(_finding("ip-timezone", "na", "consistency", "IP 时区 vs 浏览器时区", "IP 归属地不可用: " + reason))
        findings.append(_finding("ip-language", "na", "consistency", "IP 国家 vs 浏览器语言", "IP 归属地不可用: " + reason))
        findings.append(_finding("ip-route", "na", "consistency", "出口 IP 多视点一致性", "IP 归属地不可用: " + reason))

    # 24c. Volcengine WAF-style seeded probes (local replication)
    waf = sig["wafChallenge"] or {}
    if waf.get("available"):
        probes = _as_list(waf.get("probes"))
        bad = [p for p in probes if isinstance(p, dict) and p.get("ok") is False]
        unsup = [p for p in probes if isinstance(p, dict) and p.get("ok") is None]
        flags = (waf.get("baseFields") or {}).get("flags")
        bits_text = ("webdriver 位掩码 %s" % flags) if flags is not None else "位掩码不可用"
        if bad:
            findings.append(_finding("waf-probes", "warn", "stealth", "WAF 挑战探针",
                                     "探针结果与种子推导值不一致: " + "; ".join(
                                         "%s=%s(预期 %s)" % (p.get("id"), p.get("result"), p.get("expected")) for p in bad[:6])
                                     + "；" + bits_text))
        elif unsup:
            findings.append(_finding("waf-probes", "warn", "stealth", "WAF 挑战探针",
                                     "部分探针不支持/超时: %s；%s" % (
                                         ", ".join(str(p.get("id")) for p in unsup[:6]), bits_text)))
        else:
            findings.append(_finding("waf-probes", "pass", "stealth", "WAF 挑战探针",
                                     "%d 项探针与种子推导值一致；%s" % (len(probes), bits_text)))
    else:
        findings.append(_finding("waf-probes", "na", "stealth", "WAF 挑战探针", waf.get("reason") or "未采集"))

    # 24d. Browser environment audit (env_audit.js): descriptors / prototypes / toString / key sets / realm
    audit = sig["envAudit"] or {}
    if audit.get("available"):
        summary = audit.get("summary") if isinstance(audit.get("summary"), dict) else {}
        anomalies = _as_list(summary.get("anomalies"))
        detail_counts = "%s 属性 / %s 函数 / %s 原型 / %s 集合" % (
            summary.get("propertyCount", "—"), summary.get("functionCount", "—"),
            summary.get("prototypeCount", "—"), summary.get("collectionCount", "—"))
        if anomalies:
            findings.append(_finding("env-audit", "warn", "stealth", "环境属性与原型",
                                     "%d 项异常（%s）: %s" % (
                                         len(anomalies), detail_counts,
                                         "; ".join(str(a.get("title")) for a in anomalies[:6]))))
        else:
            findings.append(_finding("env-audit", "pass", "stealth", "环境属性与原型",
                                     "%s 全部符合原生形态" % detail_counts))
    else:
        findings.append(_finding("env-audit", "na", "stealth", "环境属性与原型", audit.get("reason") or "未采集"))

    # 25. WebGL / Audio repeat-render farbling
    extra = sig["canvasExtra"] or {}
    gl_rep = extra.get("webgl") if isinstance(extra.get("webgl"), dict) else {}
    if gl_rep.get("hash") is not None:
        if gl_rep.get("stable") is False:
            findings.append(_finding("webgl-farbling", "warn", "stealth", "WebGL 重复渲染",
                                     "两次 readPixels 哈希不同（WebGL 读取噪声）"))
        else:
            findings.append(_finding("webgl-farbling", "pass", "stealth", "WebGL 重复渲染", "两次读取一致"))
    else:
        findings.append(_finding("webgl-farbling", "na", "stealth", "WebGL 重复渲染", "WebGL 不可用"))
    audio_rep = extra.get("audio") if isinstance(extra.get("audio"), dict) else {}
    if audio_rep.get("hash") is not None:
        if audio_rep.get("stable") is False:
            findings.append(_finding("audio-farbling", "warn", "stealth", "Audio 重复渲染",
                                     "两次 OfflineAudioContext 渲染哈希不同（Audio 噪声）"))
        else:
            findings.append(_finding("audio-farbling", "pass", "stealth", "Audio 重复渲染", "两次渲染一致"))
    else:
        findings.append(_finding("audio-farbling", "na", "stealth", "Audio 重复渲染", "OfflineAudioContext 不可用"))

    # 26. Window geometry vs screen (weak hints)
    details = sig["envDetails"] or {}
    geometry = _as_list(details.get("geometryChecks"))
    geo_bad = [g for g in geometry if g.get("ok") is False]
    if geometry:
        if geo_bad:
            findings.append(_finding("window-geometry", "warn", "consistency", "窗口几何 vs 屏幕",
                                     "; ".join("%s（%s）" % (g.get("name"), g.get("detail")) for g in geo_bad[:5])))
        else:
            findings.append(_finding("window-geometry", "pass", "consistency", "窗口几何 vs 屏幕",
                                     "%d 项检查通过" % len(geometry)))
    else:
        findings.append(_finding("window-geometry", "na", "consistency", "窗口几何 vs 屏幕", "未采集"))

    return findings


# ---------------------------------------------------------------------------
# Scores
# ---------------------------------------------------------------------------

def score_completeness(report):
    """(score, available_sections, total_sections) from supplemental availability."""
    supplemental = (report or {}).get("supplemental")
    if not isinstance(supplemental, dict):
        return 0.0, 0, len(SUPPLEMENTAL_KEYS)
    available = 0
    for key in SUPPLEMENTAL_KEYS:
        value = supplemental.get(key)
        if isinstance(value, dict) and value.get("available") is not False:
            available += 1
    return round(100 * available / len(SUPPLEMENTAL_KEYS), 1), available, len(SUPPLEMENTAL_KEYS)


def score_consistency(findings):
    relevant = [f for f in findings if f.get("axis") == "consistency" and f.get("status") in ("pass", "warn", "fail")]
    if not relevant:
        return None
    passed = sum(1 for f in relevant if f["status"] == "pass")
    warned = sum(1 for f in relevant if f["status"] == "warn")
    failed = sum(1 for f in relevant if f["status"] == "fail")
    return round(100 * (passed + 0.5 * warned) / (passed + warned + failed), 1)


def score_stealth(sig):
    """{score, penalties} — starts at 100 and subtracts objective signals."""
    auto = sig["auto"] or {}
    tamper = sig["tamper"] or {}
    inter = sig["webglInterception"] or {}
    has_auto = bool(auto.get("available"))
    has_tamper = bool(tamper.get("available"))
    if not has_auto and not has_tamper:
        return None
    penalties = []
    if has_auto:
        issues = _to_int(auto.get("issueCount")) or len(_as_list(auto.get("issues")))
        warnings = _to_int(auto.get("warningCount")) or len(_as_list(auto.get("warnings")))
        if issues:
            penalties.append({"reason": "自动化强信号 × %d" % issues, "points": min(75, 25 * issues)})
        if warnings:
            penalties.append({"reason": "自动化弱信号 × %d" % warnings, "points": min(24, 8 * warnings)})
    patched = _to_int(tamper.get("patchedCount")) or 0
    if patched:
        penalties.append({"reason": "原生函数被改写 × %d" % patched, "points": min(30, 10 * patched)})
    structural_bad = _to_int(tamper.get("structuralBadCount")) or 0
    if structural_bad:
        penalties.append({"reason": "原型结构异常 × %d" % structural_bad, "points": min(30, 15 * structural_bad)})
    if sig.get("farbling") is True:
        penalties.append({"reason": "Canvas farbling", "points": 10})
    if inter.get("debugInfoBlocked") is True:
        penalties.append({"reason": "WebGL debug 信息被拦截", "points": 10})
    total = sum(item["points"] for item in penalties)
    return {"score": max(0, 100 - total), "penalties": penalties}


# ---------------------------------------------------------------------------
# Stability
# ---------------------------------------------------------------------------

def _ch_tuple(sig):
    ch = sig["ch"] or {}
    if not ch.get("available"):
        return None
    return [ch.get("uaFullVersion"), ch.get("brands"), ch.get("platform")]


def _fonts_installed(sig):
    fx = sig["fontsExpanded"] or {}
    if not fx.get("available"):
        return None
    return list(fx.get("installed") or [])


def _canvas_extra(sig):
    extra = sig["canvasExtra"] or {}
    if not extra.get("available"):
        return None
    return [(extra.get("text") or {}).get("hash"), (extra.get("shapes") or {}).get("hash")]


def _webgpu_tuple(sig):
    gpu = sig["webgpu"] or {}
    if not gpu.get("available") or not gpu.get("adapter"):
        return None
    return [gpu.get("vendor"), gpu.get("description")]


STABILITY_FIELDS = (
    ("visitorId", lambda s: s["visitorId"] or None),
    ("canvasHash", lambda s: s["canvasHash"] or None),
    ("webglBasic", lambda s: s["webglBasic"] or None),
    ("webglAdvanced", lambda s: s["webglAdvanced"] or None),
    ("audioHash", lambda s: s["audioHash"] or None),
    ("fonts", lambda s: s["fonts"] or None),
    ("hardware", lambda s: s["hardware"] or None),
    ("timezone", lambda s: s["timezone"] or None),
    ("clientHints", _ch_tuple),
    ("fontsInstalled", _fonts_installed),
    ("pluginsFingerprint", lambda s: (s["plugins"] or {}).get("fingerprint") or None),
    ("screen", lambda s: s["envDetails"].get("screen") or None),
    ("canvasExtra", _canvas_extra),
    ("webgpu", _webgpu_tuple),
)


def compute_stability(valid_runs):
    """Compare curated fields across repeated runs. None when fewer than 2 runs."""
    if len(valid_runs) < 2:
        return None
    sigs = [normalize_report(run["report"]) for run in valid_runs]
    fields = []
    compared = 0
    stable = 0
    for name, extractor in STABILITY_FIELDS:
        values = []
        for sig in sigs:
            try:
                values.append(extractor(sig))
            except Exception:
                values.append(None)
        if not any(value is not None for value in values):
            continue
        compared += 1
        keys = [json.dumps(value, sort_keys=True, ensure_ascii=False, default=str) if value is not None else None
                for value in values]
        is_stable = all(key is not None and key == keys[0] for key in keys)
        if is_stable:
            stable += 1
        fields.append({"field": name, "stable": is_stable})
    score = round(100 * stable / compared, 1) if compared else None
    visitor_ids = [sig["visitorId"] for sig in sigs if sig["visitorId"]]
    visitor_stable = len(visitor_ids) == len(sigs) and len(set(visitor_ids)) == 1
    return {"score": score, "fields": fields, "visitorIdStable": visitor_stable, "runsCompared": len(valid_runs)}


# ---------------------------------------------------------------------------
# Isolation (profiles within one group)
# ---------------------------------------------------------------------------

def _screen_tuple(sig):
    screen = sig["screen"] or {}
    if not screen:
        return None
    return [screen.get("width"), screen.get("height"), screen.get("availWidth"), screen.get("availHeight")]


def _short_value(value, limit=90):
    if value is None:
        return "—"
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    else:
        text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


ISOLATION_FIELDS = (
    ("visitorId", lambda s: s["visitorId"] or None),
    ("canvasHash", lambda s: s["canvasHash"] or None),
    ("webglBasic", lambda s: s["webglBasic"] or None),
    ("audioHash", lambda s: s["audioHash"] or None),
    ("fonts", lambda s: s["fonts"] or None),
    ("hardware", lambda s: s["hardware"] or None),
    ("timezone", lambda s: s["timezone"] or None),
    ("userAgent", lambda s: s["ua"] or None),
    ("chPlatform", lambda s: (s["ch"] or {}).get("platform") if (s["ch"] or {}).get("available") else None),
    ("screen", _screen_tuple),
    ("fontsInstalled", _fonts_installed),
    ("speechLanguages", lambda s: list((s["speech"] or {}).get("languages") or []) or None),
    ("pluginsFingerprint", lambda s: (s["plugins"] or {}).get("fingerprint") or None),
)


def analyze_groups(results):
    """Cross-profile comparison for targets that share a group. Mutates results' findings."""
    groups = {}
    for result in results:
        group = result["target"].get("group") or result["target"]["id"]
        groups.setdefault(group, []).append(result)

    output = {}
    for group, members in groups.items():
        profiles = {}
        for result in members:
            if not result.get("_signals"):
                continue
            profile = result["target"].get("profile") or result["target"]["id"]
            if profile not in profiles:
                profiles[profile] = result
        if len(profiles) < 2:
            continue
        items = list(profiles.items())
        field_results = []
        compared = 0
        distinct = 0
        for name, extractor in ISOLATION_FIELDS:
            values = []
            for _profile, result in items:
                try:
                    values.append(extractor(result["_signals"]))
                except Exception:
                    values.append(None)
            if sum(1 for value in values if value is not None) < 2:
                continue
            compared += 1
            keys = [json.dumps(value, sort_keys=True, ensure_ascii=False, default=str) if value is not None else None
                    for value in values]
            is_distinct = len({key for key in keys if key is not None}) > 1
            if is_distinct:
                distinct += 1
            field_results.append({
                "field": name,
                "distinct": is_distinct,
                "values": {profile: _short_value(value) for (profile, _r), value in zip(items, values)},
            })
        score = round(100 * distinct / compared, 1) if compared else None
        visitor_ids = [result["_signals"]["visitorId"] for _profile, result in items if result["_signals"]["visitorId"]]
        visitor_distinct = (len(set(visitor_ids)) > 1) if len(visitor_ids) >= 2 else None
        info = {
            "group": group,
            "profiles": [profile for profile, _result in items],
            "score": score,
            "visitorIdDistinct": visitor_distinct,
            "fields": field_results,
            "sharedFields": [field["field"] for field in field_results if not field["distinct"]],
        }
        output[group] = info
        for result in members:
            result["isolation"] = {
                "group": group,
                "score": score,
                "visitorIdDistinct": visitor_distinct,
                "profiles": info["profiles"],
                "sharedFields": info["sharedFields"],
            }
            if visitor_distinct is False:
                status, detail = "fail", "同组不同 profile 的 visitorId 相同（隔离失败）"
            elif visitor_distinct is True:
                status, detail = "pass", "不同 profile 的 visitorId 不同"
            else:
                status, detail = "na", "无法比较 visitorId"
            result["findings"].append(_finding("isolation-visitorid", status, "isolation", "跨 profile 隔离性", detail))
            recount(result)
            result["axes"]["isolation"] = score
            result["verdict"] = compute_verdict(result)
    return output


# ---------------------------------------------------------------------------
# Target analysis
# ---------------------------------------------------------------------------

def recount(result):
    counts = {"pass": 0, "warn": 0, "fail": 0, "na": 0}
    for finding in result.get("findings") or []:
        status = finding.get("status", "na")
        counts[status] = counts.get(status, 0) + 1
    result["counts"] = counts


def compute_verdict(result):
    findings = result.get("findings") or []
    if any(f.get("status") == "fail" for f in findings):
        return "fail"
    runs = result.get("runs") or {}
    axes = result.get("axes") or {}
    completeness = axes.get("completeness")
    if (runs.get("failed") or 0) > 0 or completeness is None or completeness < 70:
        return "incomplete"
    if any(f.get("status") == "warn" for f in findings):
        return "warn"
    return "pass"


def _signals_summary(sig, primary_run):
    ch = sig["ch"] or {}
    auto = sig["auto"] or {}
    tamper = sig["tamper"] or {}
    inter = sig["webglInterception"] or {}
    hardware = sig["hardware"] or {}
    fonts_expanded = sig["fontsExpanded"] or {}
    gl = sig["webgl"] or {}
    ip_loc = sig["ipLocale"] or {}
    waf = sig["wafChallenge"] or {}
    audit = sig["envAudit"] or {}
    audit_summary = audit.get("summary") if isinstance(audit.get("summary"), dict) else {}
    report = primary_run.get("report") or {}
    return {
        "visitorId": sig["visitorId"],
        "version": sig["version"],
        "userAgent": sig["ua"],
        "platform": sig["platform"],
        "chPlatform": ch.get("platform") if ch.get("available") else None,
        "chVersion": ch.get("uaFullVersion") if ch.get("available") else None,
        "chBrands": ch.get("brands") if ch.get("available") else None,
        "webglRenderer": gl.get("unmaskedRenderer") or gl.get("renderer") or inter.get("unmaskedRenderer") or inter.get("renderer") or "",
        "webglVendor": gl.get("unmaskedVendor") or gl.get("vendor") or inter.get("unmaskedVendor") or "",
        "timeZone": sig["timeZone"],
        "timezoneOffset": sig["timezoneOffset"],
        "language": sig["language"],
        "languages": sig["languages"],
        "screen": sig["screen"],
        "dpr": sig["dpr"],
        "hardwareConcurrency": hardware.get("hardwareConcurrency"),
        "deviceMemory": hardware.get("deviceMemory"),
        "maxTouchPoints": hardware.get("maxTouchPoints"),
        "fontsInstalled": fonts_expanded.get("installedCount") if fonts_expanded.get("available") else None,
        "fontListCount": len([x for x in str(sig["fonts"] or "").split(",") if x.strip()]),
        "automationIssues": _as_list(auto.get("issues")),
        "automationWarnings": _as_list(auto.get("warnings")),
        "automationBotKinds": _as_list(auto.get("botKinds")),
        "automationRtt": auto.get("rtt") if auto.get("available") else None,
        "automationNotificationInconsistent": auto.get("notificationInconsistent") if auto.get("available") else None,
        "automationEvalLength": auto.get("evalLength") if auto.get("available") else None,
        "webdriver": auto.get("webdriver") if auto.get("available") else sig["webdriverEnv"],
        "tamperPatched": tamper.get("patchedCount") if tamper.get("available") else None,
        "tamperStructuralBad": tamper.get("structuralBadCount") if tamper.get("available") else None,
        "tamperAbsent": tamper.get("absentCount") if tamper.get("available") else None,
        "crossRealmMismatches": (sig["crossRealm"] or {}).get("mismatchCount") if (sig["crossRealm"] or {}).get("available") else None,
        "uaTraitIssues": (sig["uaTraits"] or {}).get("issueCount") if (sig["uaTraits"] or {}).get("available") else None,
        "ipCountry": (sig["ipLocale"] or {}).get("countryCode") if (sig["ipLocale"] or {}).get("available") else None,
        "ipTimeZone": (sig["ipLocale"] or {}).get("ipTimeZone") if (sig["ipLocale"] or {}).get("available") else None,
        "ipTimeZoneMatch": (sig["ipLocale"] or {}).get("timeZoneMatch") if (sig["ipLocale"] or {}).get("available") else None,
        "ipLanguageMatch": (sig["ipLocale"] or {}).get("languageMatch") if (sig["ipLocale"] or {}).get("available") else None,
        "ipDomesticMasked": _vantage_field(ip_loc, "domestic", "ipMasked"),
        "ipOverseasMasked": _vantage_field(ip_loc, "overseas", "ipMasked"),
        "ipCloudflareMasked": _vantage_field(ip_loc, "cloudflare", "ipMasked"),
        "ipCloudflareColo": _vantage_field(ip_loc, "cloudflare", "colo"),
        "ipRouteConsistent": (ip_loc.get("route") or {}).get("routeConsistent") if ip_loc.get("available") else None,
        "ipSplitRoute": (ip_loc.get("route") or {}).get("splitRoute") if ip_loc.get("available") else None,
        "googleReachable": _vantage_field(ip_loc, "google", "reachable"),
        "baiduReachable": _vantage_field(ip_loc, "baidu", "reachable"),
        "wafFlags": (waf.get("baseFields") or {}).get("flags") if waf.get("available") else None,
        "wafProbeMismatches": waf.get("mismatchCount") if waf.get("available") else None,
        "wafProbeUnsupported": waf.get("unsupportedCount") if waf.get("available") else None,
        "envAuditAnomalies": audit_summary.get("anomalyCount") if audit.get("available") else None,
        "envAuditProperties": audit_summary.get("propertyCount") if audit.get("available") else None,
        "envAuditFunctions": audit_summary.get("functionCount") if audit.get("available") else None,
        "webglRepeatStable": ((sig["canvasExtra"] or {}).get("webgl") or {}).get("stable"),
        "audioRepeatStable": ((sig["canvasExtra"] or {}).get("audio") or {}).get("stable"),
        "farbling": sig["farbling"],
        "webglDebugBlocked": inter.get("debugInfoBlocked"),
        "canvasHash": sig["canvasHash"],
        "audioHash": sig["audioHash"],
        "webglAdvanced": sig["webglAdvanced"],
        "flavors": (sig["envDetails"] or {}).get("flavors"),
        "elapsed": report.get("elapsed"),
        "collectedAt": report.get("collectedAt"),
        "envPresent": isinstance(report.get("env"), dict),
    }


def normalized_ja3_hash(ja3):
    """Order-insensitive JA3 hash: sort cipher/extension/group lists before hashing.

    Chromium permutes the order of TLS extensions on every connection, so the
    plain JA3 hash changes from run to run even for the same browser binary.
    """
    try:
        parts = str(ja3 or "").split(",")
        if len(parts) != 5:
            return None
        legacy, ciphers, extensions, groups, ec_formats = parts

        def norm_list(text):
            items = [item for item in text.split("-") if item]
            try:
                items.sort(key=int)
            except Exception:
                items.sort()
            return "-".join(items)

        canonical = ",".join([legacy, norm_list(ciphers), norm_list(extensions),
                              norm_list(groups), norm_list(ec_formats)])
        return hashlib.md5(canonical.encode("ascii")).hexdigest()
    except Exception:
        return None


def summarize_tls(valid_runs):
    tls_runs = [run.get("tls") or {} for run in valid_runs]
    attempted = any(tls.get("attempted") for tls in tls_runs)
    captured = [tls for tls in tls_runs if tls.get("captured") and tls.get("ja3_hash")]
    hashes = [tls["ja3_hash"] for tls in captured]
    normalized = [h for h in (normalized_ja3_hash(tls.get("ja3")) for tls in captured) if h]
    first = captured[0] if captured else {}
    return {
        "attempted": attempted,
        "capturedCount": len(captured),
        "runCount": len(valid_runs),
        "ja3Hash": hashes[0] if hashes else None,
        "stable": (len(set(hashes)) == 1) if len(hashes) >= 2 else None,
        "normalizedHash": normalized[0] if normalized else None,
        "normalizedStable": (len(set(normalized)) == 1) if len(normalized) >= 2 else None,
        "alpn": first.get("alpn") or [],
        "supportedVersions": first.get("supported_versions") or [],
        "cipherCount": first.get("cipher_count"),
        "extensionCount": first.get("extension_count"),
        "groupCount": first.get("group_count"),
    }


def analyze_target(target, runs):
    """Analyze all runs of one target and return its result dict."""
    valid = [run for run in runs
             if run.get("status") in ("ok", "partial") and isinstance(run.get("report"), dict)]
    primary = valid[0] if valid else None
    findings = []
    sig = None
    if primary:
        sig = normalize_report(primary["report"])
        findings = run_rules(sig)

    completeness = score_completeness(primary["report"])[0] if primary else None
    consistency = score_consistency(findings)
    stealth = score_stealth(sig) if sig else None
    stability = compute_stability(valid)

    counts = {"pass": 0, "warn": 0, "fail": 0, "na": 0}
    for finding in findings:
        counts[finding.get("status", "na")] = counts.get(finding.get("status", "na"), 0) + 1

    runs_summary = {
        "total": len(runs),
        "ok": sum(1 for run in runs if run.get("status") == "ok"),
        "partial": sum(1 for run in runs if run.get("status") == "partial"),
        "failed": sum(1 for run in runs if run.get("status") not in ("ok", "partial")),
    }

    browser_version = ""
    if primary:
        browser_version = ((primary.get("browser") or {}).get("version") or
                           derive_browser_version(primary.get("report")))
    notes = []
    for run in runs:
        for note in ((run.get("diagnostics") or {}).get("notes") or []):
            if note not in notes:
                notes.append(note)

    result = {
        "target": public_target(target),
        "verdict": "incomplete",
        "axes": {
            "completeness": completeness,
            "stability": stability["score"] if stability else None,
            "consistency": consistency,
            "stealth": stealth["score"] if stealth else None,
            "isolation": None,
        },
        "counts": counts,
        "findings": findings,
        "stability": stability,
        "stealth": stealth,
        "isolation": None,
        "tls": summarize_tls(valid),
        "runs": runs_summary,
        "browserVersion": browser_version,
        "signals": _signals_summary(sig, primary) if sig and primary else None,
        "notes": notes[:12],
        "_signals": sig,
    }
    result["verdict"] = compute_verdict(result)
    return result
