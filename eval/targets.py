"""Target configuration for the external fingerprint evaluation harness.

A "target" is one browser profile to evaluate:

  chromium-exec : system Chrome/Edge launched directly (clean ordinary baseline)
  playwright    : Playwright-managed Chromium/Firefox (automation baseline)
  patchright    : patchright-managed Chromium (stealth driver baseline)
  cdp           : attach to an already running browser over CDP
  manual        : import report JSON copied from any browser page

Targets that share ``group`` are treated as profiles of the same product for
the isolation check. A group needs at least two distinct profiles to count.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent
DEFAULT_CONFIG = EVAL_DIR / "targets.json"

DEFAULTS = {"runs": 3, "timeoutSec": 75, "tls": True, "tlsTimeoutSec": 8}
VALID_KINDS = ("chromium-exec", "playwright", "patchright", "camoucat", "cdp", "manual")
VALID_CATEGORIES = ("ordinary", "fingerprint")

CHROME_ALIASES = ("chrome", "chrome.exe", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
EDGE_ALIASES = ("edge", "msedge", "msedge.exe")

PUBLIC_FIELDS = ("id", "label", "category", "kind", "group", "profile")


def default_category(kind):
    return "fingerprint" if kind in ("cdp", "manual") else "ordinary"


def public_target(target):
    """The subset of a target that is written into run files and reports."""
    return {key: target.get(key) for key in PUBLIC_FIELDS}


def _path_candidates(alias):
    alias = alias.lower()
    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", "")
        if alias in CHROME_ALIASES:
            return [
                os.environ.get("CHROME_PATH", ""),
                os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
            ]
        if alias in EDGE_ALIASES:
            return [
                os.environ.get("EDGE_PATH", ""),
                os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
                os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
                os.path.join(local, "Microsoft", "Edge", "Application", "msedge.exe"),
            ]
        return []
    if alias in CHROME_ALIASES:
        names = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]
    elif alias in EDGE_ALIASES:
        names = ["microsoft-edge", "microsoft-edge-stable"]
    else:
        names = []
    return [shutil.which(name) or "" for name in names]


def find_browser_executable(value):
    """Resolve a 'chrome' / 'edge' alias or an explicit path. Returns str | None."""
    if not value:
        return None
    text = os.path.expandvars(os.path.expanduser(str(value)))
    candidates = []
    if Path(text).is_absolute() or os.sep in text or "/" in text:
        candidates.append(text)
        if not Path(text).is_absolute():
            candidates.append(str(EVAL_DIR / text))
            candidates.append(str(REPO_ROOT / text))
    else:
        candidates.extend(_path_candidates(text))
        found = shutil.which(text)
        if found:
            candidates.append(found)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate))
    return None


def _resolve_path(value):
    path = Path(str(value))
    return path if path.is_absolute() else (EVAL_DIR / path).resolve()


def _is_system_profile_dir(path_str):
    norm = str(Path(path_str)).replace("\\", "/").lower()
    return (
        "google/chrome/user data" in norm
        or "microsoft/edge/user data" in norm
        or "mozilla/firefox/profiles" in norm
    )


def normalize_target(raw, defaults):
    if not isinstance(raw, dict):
        raise ValueError("target must be a JSON object")
    kind = raw.get("kind")
    if kind not in VALID_KINDS:
        raise ValueError("unknown kind: %r (expected one of %s)" % (kind, ", ".join(VALID_KINDS)))
    tid = str(raw.get("id") or "").strip()
    if not tid:
        raise ValueError("target id is required")

    target = dict(raw)
    target["id"] = tid
    target["label"] = str(raw.get("label") or tid)
    target["kind"] = kind
    target["category"] = str(raw.get("category") or default_category(kind))
    if target["category"] not in VALID_CATEGORIES:
        raise ValueError("%s: category must be ordinary or fingerprint" % tid)
    target["group"] = str(raw.get("group") or tid)
    target["profile"] = str(raw.get("profile") or tid)
    target["enabled"] = bool(raw.get("enabled", True))
    target["runs"] = int(raw.get("runs", defaults["runs"]))
    if target["runs"] < 1:
        raise ValueError("%s: runs must be >= 1" % tid)
    target["timeoutSec"] = float(raw.get("timeoutSec", defaults["timeoutSec"]))
    target["tls"] = bool(raw.get("tls", defaults["tls"]))
    target["tlsTimeoutSec"] = float(raw.get("tlsTimeoutSec", defaults["tlsTimeoutSec"]))
    target["args"] = [str(a) for a in (raw.get("args") or [])]

    if kind in ("chromium-exec", "playwright", "patchright"):
        target["headless"] = bool(raw.get("headless", kind != "chromium-exec"))
        profile_dir = raw.get("profileDir")
        target["profileDir"] = str(_resolve_path(profile_dir)) if profile_dir else str(EVAL_DIR / ".profiles" / tid)
        if _is_system_profile_dir(target["profileDir"]):
            raise ValueError("%s: profileDir must not point at a browser's default User Data directory" % tid)

    if kind == "chromium-exec":
        target["executable"] = str(raw.get("executable") or "chrome")
    elif kind == "playwright":
        browser = raw.get("browser") or "chromium"
        if browser not in ("chromium", "firefox"):
            raise ValueError("%s: playwright browser must be chromium or firefox" % tid)
        target["browser"] = browser
        target["executable"] = raw.get("executable")
    elif kind == "patchright":
        target["browser"] = "chromium"
        target["executable"] = raw.get("executable")
    elif kind == "camoucat":
        target["browser"] = "firefox"
        target["headless"] = bool(raw.get("headless", True))
        target["executable"] = raw.get("executable")
        target["persistent"] = bool(raw.get("persistent", False))
        for key in ("os", "locale"):
            if raw.get(key) is not None:
                target[key] = raw[key]
        if "canvasNoise" in raw:
            target["canvasNoise"] = bool(raw["canvasNoise"])
        if raw.get("webgl") is not None:
            target["webgl"] = ([str(x) for x in raw["webgl"]] if isinstance(raw["webgl"], list)
                               else raw["webgl"])
        target["profileDir"] = (str(_resolve_path(raw["profileDir"])) if raw.get("profileDir")
                                else str(EVAL_DIR / ".profiles" / tid))
        if _is_system_profile_dir(target["profileDir"]):
            raise ValueError("%s: profileDir must not point at a browser's default User Data directory" % tid)
    elif kind == "cdp":
        endpoint = raw.get("endpoint")
        if not endpoint:
            raise ValueError("%s: cdp target needs an endpoint" % tid)
        target["endpoint"] = str(endpoint)
    elif kind == "manual":
        if raw.get("files"):
            target["files"] = [str(item) for item in raw["files"]]
        target["dir"] = str(_resolve_path(raw.get("dir") or ("inbox/" + tid)))
    return target


def load_config(path=None):
    """Load and validate a targets JSON file. Returns {path, defaults, targets}."""
    if path:
        cfg_path = Path(path)
        if not cfg_path.is_absolute() and not cfg_path.exists():
            cfg_path = EVAL_DIR / cfg_path
    else:
        cfg_path = DEFAULT_CONFIG
    cfg_path = cfg_path.resolve()
    with open(cfg_path, "r", encoding="utf-8-sig") as handle:
        raw = json.load(handle)

    defaults = dict(DEFAULTS)
    defaults.update(raw.get("defaults") or {})
    targets = []
    seen_ids = set()
    seen_gp = set()
    for item in raw.get("targets") or []:
        target = normalize_target(item, defaults)
        if target["id"] in seen_ids:
            raise ValueError("duplicate target id: %s" % target["id"])
        seen_ids.add(target["id"])
        key = (target["group"], target["profile"])
        if key in seen_gp:
            raise ValueError("duplicate (group, profile): %r" % (key,))
        seen_gp.add(key)
        targets.append(target)
    return {"path": str(cfg_path), "defaults": defaults, "targets": targets}


def manual_files(target):
    """Files that a manual target imports, sorted by mtime."""
    import glob

    files = []
    for pattern in target.get("files") or []:
        path = Path(pattern)
        if not path.is_absolute():
            path = EVAL_DIR / path
        files.extend(glob.glob(str(path)))
    directory = target.get("dir")
    if directory and Path(directory).is_dir():
        files.extend(str(p) for p in Path(directory).glob("*.json"))
    out, seen = [], set()
    for item in files:
        key = os.path.normcase(os.path.abspath(item))
        if key in seen or not os.path.isfile(item):
            continue
        seen.add(key)
        out.append(item)
    out.sort(key=lambda p: (os.path.getmtime(p), p))
    return out


def _cdp_reachable(endpoint, timeout=1.5):
    try:
        base = endpoint if endpoint.startswith("http") else "http://127.0.0.1:9222"
        url = base.rstrip("/") + "/json/version"
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False


def availability(target):
    """Short human-readable availability/state string for the `list` command."""
    kind = target["kind"]
    if kind == "chromium-exec":
        exe = find_browser_executable(target.get("executable"))
        return ("找到: " + exe) if exe else ("未找到可执行文件: " + str(target.get("executable")))
    if kind == "playwright":
        exe = find_browser_executable(target.get("executable")) if target.get("executable") else None
        if target.get("executable") and not exe:
            return "未找到可执行文件: " + str(target.get("executable"))
        return ("Playwright 内置 %s" % target.get("browser", "chromium")) + (" + " + exe if exe else "")
    if kind == "patchright":
        return "patchright 内置 chromium"
    if kind == "camoucat":
        exe_value = target.get("executable")
        if exe_value:
            exe = find_browser_executable(exe_value)
            return ("找到: " + exe) if exe else ("未找到可执行文件: " + str(exe_value))
        return "camoucat 已安装的 Firefox 构建"
    if kind == "cdp":
        return ("可达: " + target["endpoint"]) if _cdp_reachable(target["endpoint"]) else ("不可达: " + target["endpoint"])
    if kind == "manual":
        files = manual_files(target)
        return "报告 %d 份（%s）" % (len(files), target.get("dir"))
    return ""
