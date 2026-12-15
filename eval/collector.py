"""Browser collection for the external fingerprint evaluation harness.

Each target is collected into one or more "run" dicts (schemaVersion 1):

  * chromium-exec : spawn Chrome/Edge directly with --remote-debugging-port=0,
                    attach over CDP, never pass --enable-automation
  * playwright    : Playwright-managed Chromium / Firefox (automation baseline)
  * patchright    : patchright-managed Chromium (stealth driver baseline)
  * cdp           : attach to an already running browser (fingerprint browsers)
  * manual        : import window._lastReport JSON copied from any browser page

Every run opens the existing detection page (test_fp.html) on a local static
server, waits for window._lastReport, optionally captures the browser's TLS
ClientHello (JA3), and records diagnostics. Nothing is emulated or spoofed.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import contextlib
import warnings
import threading
import time
import uuid
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from analyze import derive_browser_version, validate_report
from targets import EVAL_DIR, REPO_ROOT, find_browser_executable, manual_files, public_target

RUN_SCHEMA_VERSION = 1
MAX_MANUAL_BYTES = 20 * 1024 * 1024
CHROMIUM_STD_ARGS = ["--no-first-run", "--no-default-browser-check"]


def utc_now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Static server (ES modules + importmap need HTTP and a real JS MIME type)
# ---------------------------------------------------------------------------

class EvalStore:
    """Thread-safe handoff for reports posted by test_fp.html?eval=<token>."""

    def __init__(self):
        self._condition = threading.Condition()
        self._reports = {}

    def put(self, token, report):
        with self._condition:
            self._reports[token] = report
            self._condition.notify_all()

    def wait(self, token, timeout):
        with self._condition:
            self._condition.wait_for(lambda: token in self._reports, timeout=max(0.0, timeout))
            return self._reports.pop(token, None)


class _QuietHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, directory=None, eval_store=None, **kwargs):
        self.eval_store = eval_store
        super().__init__(*args, directory=directory, **kwargs)

    def guess_type(self, path):
        lower = str(path).lower()
        if lower.endswith(".js") or lower.endswith(".mjs"):
            return "text/javascript"
        if lower.endswith(".json"):
            return "application/json"
        if lower.endswith(".css"):
            return "text/css"
        if lower.endswith(".wasm"):
            return "application/wasm"
        return super().guess_type(path)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/__eval_report":
            self.send_error(404)
            return
        token = (parse_qs(parsed.query).get("id") or [""])[0]
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 8 * 1024 * 1024:
                raise ValueError("bad Content-Length")
            report = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(report, dict) or self.eval_store is None or not token:
                raise ValueError("bad payload or token")
        except Exception:
            self.send_error(400)
            return
        self.eval_store.put(token, report)
        self.send_response(204)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):  # keep the console clean
        return


class StaticSiteServer:
    """Serve the repo root on 127.0.0.1:<ephemeral> in a daemon thread."""

    def __init__(self, root=REPO_ROOT):
        self.store = EvalStore()
        handler = partial(_QuietHandler, directory=str(root), eval_store=self.store)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    @property
    def base_url(self):
        return "http://127.0.0.1:%d" % self.port

    def stop(self):
        try:
            self.httpd.shutdown()
        except Exception:
            pass
        try:
            self.httpd.server_close()
        except Exception:
            pass

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()


# ---------------------------------------------------------------------------
# TLS / JA3 capture (reuses tools/tls_ja3_capture.py)
# ---------------------------------------------------------------------------

_TLS_MODULE = None


def _tls_module():
    global _TLS_MODULE
    if _TLS_MODULE is None:
        path = REPO_ROOT / "tools" / "tls_ja3_capture.py"
        spec = importlib.util.spec_from_file_location("fp_eval_tls_ja3", str(path))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _TLS_MODULE = module
    return _TLS_MODULE


class TlsCapture:
    """One-shot TCP listener that reads a browser's TLS ClientHello and returns JA3."""

    def __init__(self, timeout=8.0):
        self.timeout = float(timeout)
        self.result = None
        self.port = None
        self._sock = None
        self._thread = None
        self._stopped = threading.Event()

    def start(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(5)
        self._sock.settimeout(0.2)
        self.port = self._sock.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return self

    def _serve(self):
        module = _tls_module()
        deadline = time.time() + self.timeout
        while time.time() < deadline and not self._stopped.is_set():
            try:
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(2.0)
                body = module.read_client_hello(conn)
                fingerprint = module.build_ja3(module.parse_client_hello(body))
                fingerprint["remote"] = "%s:%s" % (addr[0], addr[1])
                self.result = fingerprint
            except Exception as exc:
                self.result = {"error": "%s: %s" % (type(exc).__name__, exc)}
            finally:
                try:
                    conn.close()
                except OSError:
                    pass
            if self.result and self.result.get("ja3_hash"):
                break

    def wait(self, timeout=None):
        if self._thread is not None:
            self._thread.join(timeout if timeout is not None else self.timeout + 1.0)
        return self.result

    def stop(self):
        self._stopped.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(0.5)


def capture_tls(page, timeout=8.0):
    """Ask the page's browser to emit a ClientHello to a local listener."""
    out = {"attempted": True, "captured": False}
    capture = TlsCapture(timeout).start()
    url = "https://127.0.0.1:%d/" % capture.port
    try:
        try:
            page.evaluate(
                "(url) => { try { fetch(url, {mode: 'no-cors', cache: 'no-store'}).catch(() => {}); } catch (e) {} }",
                url,
            )
        except Exception:
            pass
        result = capture.wait(timeout=min(4.0, timeout))
        if not (result and result.get("ja3_hash")):
            tab = None
            try:
                tab = page.context.new_page()
                try:
                    tab.goto(url, wait_until="commit", timeout=int(max(1.0, min(4.0, timeout)) * 1000))
                except Exception:
                    pass  # the listener closes the socket on purpose
                result = capture.wait(timeout=max(0.5, timeout - 4.0))
            except Exception as exc:
                out["error"] = "%s: %s" % (type(exc).__name__, exc)
            finally:
                if tab is not None:
                    try:
                        tab.close()
                    except Exception:
                        pass
        if result and result.get("ja3_hash"):
            out.update({
                "captured": True,
                "ja3": result.get("ja3"),
                "ja3_hash": result.get("ja3_hash"),
                "sni": result.get("sni"),
                "alpn": result.get("alpn") or [],
                "supported_versions": result.get("supported_versions") or [],
                "cipher_count": result.get("cipher_count"),
                "extension_count": result.get("extension_count"),
                "group_count": result.get("group_count"),
            })
        elif result and result.get("error"):
            out["error"] = result["error"]
        else:
            out["error"] = "no ClientHello captured"
    finally:
        capture.stop()
    return out


# ---------------------------------------------------------------------------
# Page collection
# ---------------------------------------------------------------------------

def _attach_diagnostics(page):
    diagnostics = {"pageErrors": [], "consoleErrors": [], "requestFailures": [], "notes": []}
    try:
        page.on("pageerror", lambda exc: diagnostics["pageErrors"].append(str(exc)[:500]))
    except Exception:
        pass

    def _on_console(msg):
        try:
            if msg.type == "error":
                diagnostics["consoleErrors"].append(str(msg.text)[:500])
        except Exception:
            pass

    try:
        page.on("console", _on_console)
    except Exception:
        pass

    def _on_request_failed(request):
        try:
            diagnostics["requestFailures"].append("%s %s: %s" % (request.method, request.url, request.failure))
        except Exception:
            pass

    try:
        page.on("requestfailed", _on_request_failed)
    except Exception:
        pass
    try:
        page.on("dialog", lambda dialog: dialog.dismiss())
    except Exception:
        pass
    return diagnostics


def _trim_diagnostics(diagnostics):
    for key in ("pageErrors", "consoleErrors", "requestFailures"):
        if len(diagnostics.get(key) or []) > 15:
            diagnostics[key] = diagnostics[key][:15]
    if len(diagnostics.get("notes") or []) > 15:
        diagnostics["notes"] = diagnostics["notes"][:15]
    return diagnostics


def failed_run(target, run_index, mode, message):
    return {
        "schemaVersion": RUN_SCHEMA_VERSION,
        "runId": uuid.uuid4().hex[:12],
        "target": public_target(target),
        "runIndex": run_index,
        "mode": mode,
        "status": "failed",
        "startedAt": utc_now_iso(),
        "durationMs": 0,
        "browser": {"version": "", "executable": target.get("executable") or None},
        "report": None,
        "tls": {"attempted": False, "captured": False},
        "diagnostics": {"pageErrors": [], "consoleErrors": [], "requestFailures": [], "notes": [str(message)]},
    }


def collect_from_page(page, target, base_url, run_index, mode, browser_version="",
                      tls_enabled=True, tls_timeout=8.0, timeout_sec=75.0):
    """Load test_fp.html in an open page and return one run dict."""
    started = utc_now_iso()
    started_clock = time.time()
    diagnostics = _attach_diagnostics(page)
    report = None
    status = "failed"
    tls = {"attempted": False, "captured": False}
    try:
        page.goto(base_url + "/test_fp.html", wait_until="load", timeout=int(timeout_sec * 1000))
        page.wait_for_function(
            "() => (typeof window._lastReport !== 'undefined' && window._lastReport !== null)"
            " || !!document.getElementById('fp-report-data')",
            timeout=int(timeout_sec * 1000),
        )
        # Prefer the DOM mirror: it is visible from isolated worlds too (patchright
        # evaluates scripts in an isolated context that cannot see window._lastReport).
        report = page.evaluate(
            "() => {"
            " const node = document.getElementById('fp-report-data');"
            " if (node && node.textContent) { try { return JSON.parse(node.textContent); } catch (e) {} }"
            " return (typeof window._lastReport !== 'undefined') ? window._lastReport : null;"
            " }"
        )
    except Exception as exc:
        diagnostics["notes"].append("%s: %s" % (type(exc).__name__, str(exc)[:300]))
        try:
            status_text = page.evaluate(
                "() => { const el = document.getElementById('status'); return el ? el.textContent : null; }"
            )
            if status_text:
                diagnostics["notes"].append("page status: " + str(status_text)[:200])
        except Exception:
            pass

    if report is not None:
        ok, status, issues = validate_report(report)
        for issue in issues[:10]:
            diagnostics["notes"].append(issue)
        if tls_enabled and status in ("ok", "partial"):
            tls = capture_tls(page, timeout=tls_timeout)

    version = browser_version or (derive_browser_version(report) if report is not None else "")
    return {
        "schemaVersion": RUN_SCHEMA_VERSION,
        "runId": uuid.uuid4().hex[:12],
        "target": public_target(target),
        "runIndex": run_index,
        "mode": mode,
        "status": status,
        "startedAt": started,
        "durationMs": int((time.time() - started_clock) * 1000),
        "browser": {"version": version, "executable": target.get("executable") or None},
        "report": report,
        "tls": tls,
        "diagnostics": _trim_diagnostics(diagnostics),
    }


def _num_runs(target, runs_override):
    return int(runs_override) if runs_override else int(target.get("runs") or 1)


def _terminate(proc):
    """Close a browser we launched: graceful WM_CLOSE first on Windows, then terminate."""
    if proc is None or proc.poll() is not None:
        return
    if sys.platform == "win32":
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=8)
        except Exception:
            pass
        try:
            proc.wait(timeout=4)
            return
        except Exception:
            pass
    try:
        proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=3)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Session kinds
# ---------------------------------------------------------------------------

def _collect_chromium_exec(target, server, runs_override=None, tls_enabled=True,
                           tls_timeout=8.0, timeout_sec=75.0, headless_override=None):
    """Launch Chrome/Edge directly (no remote debugging, no --enable-automation).

    The page opened as test_fp.html?eval=<token> posts window._lastReport back
    to the local static server, so the browser stays a clean ordinary browser:
    no CDP attach, navigator.webdriver remains false.
    """
    exe = find_browser_executable(target.get("executable"))
    if not exe:
        return [failed_run(target, 0, "launch", "browser executable not found: %s" % target.get("executable"))]
    headless = target["headless"] if headless_override is None else bool(headless_override)
    profile_dir = Path(target["profileDir"])
    profile_dir.mkdir(parents=True, exist_ok=True)
    runs = []
    for index in range(_num_runs(target, runs_override)):
        started = utc_now_iso()
        clock = time.time()
        diagnostics = {"pageErrors": [], "consoleErrors": [], "requestFailures": [], "notes": []}
        token = uuid.uuid4().hex
        capture = TlsCapture(max(tls_timeout, 30.0)).start() if tls_enabled else None
        query = "eval=" + token + (("&tls=%d" % capture.port) if capture else "")
        url = "%s/test_fp.html?%s" % (server.base_url, query)
        args = [exe, "--user-data-dir=%s" % profile_dir]
        args.extend(CHROMIUM_STD_ARGS)
        if headless:
            args.append("--headless=new")
        args.extend(target.get("args") or [])
        args.append(url)
        proc = None
        report = None
        tls = {"attempted": bool(tls_enabled), "captured": False}
        try:
            proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            deadline = time.time() + timeout_sec
            while time.time() < deadline:
                report = server.store.wait(token, timeout=0.5)
                if report is not None:
                    break
                if proc.poll() is not None:
                    report = server.store.wait(token, timeout=0.2)
                    if report is None:
                        diagnostics["notes"].append(
                            "browser exited early (code %s) before posting the report" % proc.returncode)
                    break
            if report is None and not diagnostics["notes"]:
                diagnostics["notes"].append(
                    "report POST timeout after %.0fs (browser did not post window._lastReport)" % timeout_sec)
            if capture is not None:
                result = capture.wait(timeout=(tls_timeout + 1.0) if report is not None else 0.5)
                if result and result.get("ja3_hash"):
                    tls.update({
                        "captured": True,
                        "ja3": result.get("ja3"),
                        "ja3_hash": result.get("ja3_hash"),
                        "sni": result.get("sni"),
                        "alpn": result.get("alpn") or [],
                        "supported_versions": result.get("supported_versions") or [],
                        "cipher_count": result.get("cipher_count"),
                        "extension_count": result.get("extension_count"),
                        "group_count": result.get("group_count"),
                    })
                elif result and result.get("error"):
                    tls["error"] = result["error"]
                elif report is not None:
                    tls["error"] = "no ClientHello captured"
        except Exception as exc:
            diagnostics["notes"].append("%s: %s" % (type(exc).__name__, exc))
        finally:
            if capture is not None:
                capture.stop()
            _terminate(proc)

        if report is not None:
            _ok, status, issues = validate_report(report)
            for issue in issues[:10]:
                diagnostics["notes"].append(issue)
        else:
            status = "failed"
        runs.append({
            "schemaVersion": RUN_SCHEMA_VERSION,
            "runId": uuid.uuid4().hex[:12],
            "target": public_target(target),
            "runIndex": index,
            "mode": "launch",
            "status": status,
            "startedAt": started,
            "durationMs": int((time.time() - clock) * 1000),
            "browser": {"version": derive_browser_version(report) if report else "", "executable": exe},
            "report": report,
            "tls": tls,
            "diagnostics": _trim_diagnostics(diagnostics),
        })
    return runs


def _collect_playwright_like(target, base_url, driver="playwright", runs_override=None,
                             tls_enabled=True, tls_timeout=8.0, timeout_sec=75.0, headless_override=None):
    if driver == "patchright":
        from patchright.sync_api import sync_playwright
    else:
        from playwright.sync_api import sync_playwright

    engine = target.get("browser") or "chromium"
    headless = target["headless"] if headless_override is None else bool(headless_override)
    profile_dir = Path(target["profileDir"])
    profile_dir.mkdir(parents=True, exist_ok=True)
    runs = []
    try:
        with sync_playwright() as pw:
            browser_type = getattr(pw, engine)
            exe_value = target.get("executable")
            executable = find_browser_executable(exe_value) if exe_value else None
            if exe_value and not executable:
                return [failed_run(target, 0, "launch", "browser executable not found: %s" % exe_value)]
            kwargs = {"headless": headless, "no_viewport": True}
            extra_args = list(target.get("args") or [])
            if engine == "chromium":
                extra_args = CHROMIUM_STD_ARGS + extra_args
            if extra_args:
                kwargs["args"] = extra_args
            if executable:
                kwargs["executable_path"] = executable
            context = browser_type.launch_persistent_context(str(profile_dir), **kwargs)
            browser_version = ""
            try:
                if context.browser is not None:
                    browser_version = context.browser.version or ""
            except Exception:
                pass
            try:
                for index in range(_num_runs(target, runs_override)):
                    page = context.new_page()
                    try:
                        runs.append(collect_from_page(page, target, base_url, index, "launch", browser_version,
                                                      tls_enabled, tls_timeout, timeout_sec))
                    finally:
                        try:
                            page.close()
                        except Exception:
                            pass
            finally:
                try:
                    context.close()
                except Exception:
                    pass
    except Exception as exc:
        runs.append(failed_run(target, len(runs), "launch", "%s: %s" % (type(exc).__name__, exc)))
    return runs


@contextlib.contextmanager
def _quiet():
    """Silence Camoucat's launch banners / leak warnings while it starts."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
        yield


def _collect_camoucat(target, server, runs_override=None, tls_enabled=True, tls_timeout=8.0,
                      timeout_sec=75.0, headless_override=None):
    """Camoucat (formerly Camoufox): Firefox-based anti-detect browser.

    Driven through its own Playwright launcher (``camoucat.sync_api.Camoucat``).
    Each non-persistent launch draws a fresh identity; pass ``persistent: true``
    to keep one identity in ``profileDir`` (needs a browser build that matches
    the installed Playwright).
    """
    warnings.filterwarnings("ignore")
    try:
        from camoucat.sync_api import Camoucat
    except Exception as exc:
        return [failed_run(target, 0, "launch",
                           "camoucat package not available: %s: %s" % (type(exc).__name__, exc))]
    exe_value = target.get("executable")
    executable = find_browser_executable(exe_value) if exe_value else None
    if exe_value and not executable:
        return [failed_run(target, 0, "launch", "browser executable not found: %s" % exe_value)]
    headless = target["headless"] if headless_override is None else bool(headless_override)
    options = {"headless": headless, "geoip": False}
    if executable:
        options["executable_path"] = executable
    if target.get("os"):
        options["os"] = target["os"]
    if target.get("locale"):
        options["locale"] = target["locale"]
    if target.get("canvasNoise") is not None:
        options["canvas_noise"] = bool(target["canvasNoise"])
        options["i_know_what_im_doing"] = True
    if target.get("webgl"):
        vendor, renderer = target["webgl"]
        options["webgl_config"] = (str(vendor), str(renderer))
    if target.get("persistent"):
        options["persistent_context"] = True
        options["user_data_dir"] = target["profileDir"]
        Path(target["profileDir"]).mkdir(parents=True, exist_ok=True)
    runs = []
    base_url = server.base_url
    for index in range(_num_runs(target, runs_override)):
        manager = None
        try:
            with _quiet():
                manager = Camoucat(**options)
                browser_or_context = manager.__enter__()
            version = ""
            try:
                version = getattr(browser_or_context, "version", "") or ""
            except Exception:
                pass
            page = browser_or_context.new_page()
            try:
                runs.append(collect_from_page(page, target, base_url, index, "launch", version,
                                              tls_enabled, tls_timeout, timeout_sec))
            finally:
                try:
                    page.close()
                except Exception:
                    pass
        except Exception as exc:
            runs.append(failed_run(target, index, "launch", "%s: %s" % (type(exc).__name__, str(exc)[:400])))
        finally:
            if manager is not None:
                try:
                    manager.__exit__(None, None, None)
                except Exception:
                    pass
    return runs


def _collect_cdp(target, base_url, runs_override=None, tls_enabled=True, tls_timeout=8.0, timeout_sec=75.0):
    from playwright.sync_api import sync_playwright

    endpoint = target["endpoint"]
    runs = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(endpoint)
            try:
                version = ""
                try:
                    version = browser.version or ""
                except Exception:
                    pass
                context = browser.contexts[0] if browser.contexts else browser.new_context()
                for index in range(_num_runs(target, runs_override)):
                    page = context.new_page()
                    try:
                        runs.append(collect_from_page(page, target, base_url, index, "cdp", version,
                                                      tls_enabled, tls_timeout, timeout_sec))
                    finally:
                        try:
                            page.close()
                        except Exception:
                            pass
            finally:
                # Connected browsers: disconnect only; never close the user's browser.
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as exc:
        runs.append(failed_run(target, len(runs), "cdp", "%s: %s" % (type(exc).__name__, exc)))
    return runs


def _collect_manual(target, max_bytes=MAX_MANUAL_BYTES):
    files = manual_files(target)
    if not files:
        return [failed_run(
            target, 0, "manual",
            "未提供报告文件：把「复制报告 JSON」保存到 %s" % target.get("dir"),
        )]
    runs = []
    for index, path in enumerate(files):
        started = utc_now_iso()
        clock = time.time()
        diagnostics = {"pageErrors": [], "consoleErrors": [], "requestFailures": [], "notes": []}
        tls = {"attempted": False, "captured": False}
        report = None
        status = "failed"
        try:
            size = os.path.getsize(path)
            if size > max_bytes:
                raise ValueError("file too large (%d bytes)" % size)
            with open(path, "r", encoding="utf-8-sig") as handle:
                data = json.load(handle)
            if isinstance(data, dict) and isinstance(data.get("report"), dict):
                report = data["report"]
                if isinstance(data.get("tls"), dict):
                    tls = data["tls"]
                diagnostics["notes"].append("imported from run artifact: " + os.path.basename(path))
            else:
                report = data
                diagnostics["notes"].append("imported report: " + os.path.basename(path))
            _ok, status, issues = validate_report(report)
            for issue in issues[:10]:
                diagnostics["notes"].append(issue)
        except Exception as exc:
            diagnostics["notes"].append("%s: %s" % (type(exc).__name__, exc))
            report = None
            status = "failed"
        runs.append({
            "schemaVersion": RUN_SCHEMA_VERSION,
            "runId": uuid.uuid4().hex[:12],
            "target": public_target(target),
            "runIndex": index,
            "mode": "manual",
            "status": status,
            "startedAt": started,
            "durationMs": int((time.time() - clock) * 1000),
            "browser": {"version": derive_browser_version(report) if report else "", "executable": None},
            "report": report,
            "tls": tls,
            "diagnostics": _trim_diagnostics(diagnostics),
        })
    return runs


def collect_target(target, server, headless_override=None, runs_override=None, tls_override=None):
    """Collect all runs for one normalized target. ``server`` is a StaticSiteServer."""
    kind = target["kind"]
    if kind == "manual":
        return _collect_manual(target)
    base_url = server.base_url
    tls_enabled = target["tls"] if tls_override is None else bool(tls_override)
    tls_timeout = float(target.get("tlsTimeoutSec") or 8.0)
    timeout_sec = float(target.get("timeoutSec") or 75.0)
    if kind == "chromium-exec":
        return _collect_chromium_exec(target, server, runs_override, tls_enabled, tls_timeout,
                                      timeout_sec, headless_override)
    if kind == "playwright":
        return _collect_playwright_like(target, base_url, "playwright", runs_override, tls_enabled,
                                        tls_timeout, timeout_sec, headless_override)
    if kind == "patchright":
        return _collect_playwright_like(target, base_url, "patchright", runs_override, tls_enabled,
                                        tls_timeout, timeout_sec, headless_override)
    if kind == "camoucat":
        return _collect_camoucat(target, server, runs_override, tls_enabled, tls_timeout,
                                 timeout_sec, headless_override)
    if kind == "cdp":
        return _collect_cdp(target, base_url, runs_override, tls_enabled, tls_timeout, timeout_sec)
    raise ValueError("unknown target kind: %s" % kind)
