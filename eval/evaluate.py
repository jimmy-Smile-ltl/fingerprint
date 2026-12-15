#!/usr/bin/env python3
"""External fingerprint evaluation harness CLI.

Evaluates ordinary browsers and fingerprint (anti-detect) browsers from the
outside: launch or attach to each target, load the existing 28-dimension
detection page (test_fp.html), collect ``window._lastReport``, optionally
capture the TLS ClientHello (JA3), then analyze and compare.

Usage:
  python eval/evaluate.py list
  python eval/evaluate.py run [IDS...] [--runs N] [--headed|--headless]
                              [--tls|--no-tls] [--manual LABEL=FILE ...]
                              [--group G] [--timeout S] [--out DIR]
                              [--config FILE] [--open]
  python eval/evaluate.py import --target <id> --file <report.json>

On Windows use the real Python (e.g. ``py -3.12``), not the WindowsApps stub.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

from analyze import analyze_groups, analyze_target, validate_report
from collector import StaticSiteServer, collect_target, failed_run, utc_now_iso
from reporting import VERDICT_LABELS, build_summary, print_console_table, write_reports
from targets import EVAL_DIR, REPO_ROOT, availability, load_config, normalize_target

MAX_IMPORT_BYTES = 20 * 1024 * 1024


def _setup_console():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _cell_len(text):
    return sum(2 if ord(ch) > 0x2E7F else 1 for ch in str(text))


def _pad(text, width):
    text = str(text)
    length = _cell_len(text)
    return text if length >= width else text + " " * (width - length)


def _print_table(headers, rows):
    widths = []
    for index, header in enumerate(headers):
        width = _cell_len(header)
        for row in rows:
            width = max(width, _cell_len(row[index]))
        widths.append(width + 2)
    print("  ".join(_pad(h, w) for h, w in zip(headers, widths)).rstrip())
    print("  ".join("-" * max(1, w - 1) for w in widths).rstrip())
    for row in rows:
        print("  ".join(_pad(cell, w) for cell, w in zip(row, widths)).rstrip())


def _resolve_manual_file(value):
    path = Path(value)
    if path.is_absolute():
        return str(path)
    if path.exists():
        return str(path.resolve())
    alt = EVAL_DIR / path
    if alt.exists():
        return str(alt.resolve())
    return str(path)  # maybe a glob relative to eval/, resolved later by manual_files()


def cmd_list(args):
    config = load_config(args.config)
    rows = []
    for target in config["targets"]:
        rows.append([
            target["id"], target["kind"], target["category"],
            "%s/%s" % (target["group"], target["profile"]),
            str(target["runs"]), "yes" if target["enabled"] else "no",
            availability(target),
        ])
    print("config: %s" % config["path"])
    _print_table(["id", "kind", "category", "group/profile", "runs", "on", "state"], rows)
    return 0


def cmd_import(args):
    config = load_config(args.config)
    target = next((t for t in config["targets"] if t["id"] == args.target), None)
    if target is None:
        raise SystemExit("unknown target id: %s (add a kind=manual target to %s first)" % (args.target, config["path"]))
    if target["kind"] != "manual":
        raise SystemExit("target %s is kind=%s; import only works with kind=manual" % (args.target, target["kind"]))
    source = Path(args.file)
    if not source.is_file():
        raise SystemExit("file not found: %s" % source)
    if source.stat().st_size > MAX_IMPORT_BYTES:
        raise SystemExit("file is larger than %d bytes" % MAX_IMPORT_BYTES)
    try:
        text = source.read_text(encoding="utf-8-sig")
        data = json.loads(text)
    except Exception as exc:
        raise SystemExit("not valid JSON: %s" % exc)
    report = data.get("report") if isinstance(data, dict) and isinstance(data.get("report"), dict) else data
    ok, _status, issues = validate_report(report)
    if not ok:
        raise SystemExit("not a valid _lastReport JSON: " + "; ".join(issues))
    dest_dir = Path(target.get("dir") or (EVAL_DIR / "inbox" / target["id"]))
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    dest = dest_dir / ("%s-%s" % (stamp, source.name))
    dest.write_text(text, encoding="utf-8")
    print("imported -> %s" % dest)
    print("next    -> python eval/evaluate.py run %s" % target["id"])
    return 0


def _build_manual_targets(items, defaults):
    manual_map = {}
    for item in items or []:
        if "=" not in item:
            raise SystemExit("--manual expects LABEL=FILE, got: %s" % item)
        label, file_value = item.split("=", 1)
        label = label.strip()
        file_value = file_value.strip()
        if not label or not file_value:
            raise SystemExit("--manual expects LABEL=FILE, got: %s" % item)
        manual_map.setdefault(label, []).append(_resolve_manual_file(file_value))
    targets = []
    for label, files in manual_map.items():
        raw = {
            "id": "manual-" + label,
            "label": "手动导入 · " + label,
            "category": "fingerprint",
            "kind": "manual",
            "files": files,
            "group": "manual",
            "profile": label,
        }
        targets.append(normalize_target(raw, defaults))
    return targets


def _select_targets(args, config):
    config_targets = config["targets"]
    manual_targets = _build_manual_targets(args.manual, config["defaults"])
    all_targets = config_targets + manual_targets
    if args.ids:
        by_id = {target["id"]: target for target in all_targets}
        missing = [name for name in args.ids if name not in by_id]
        if missing:
            raise SystemExit("unknown target id: %s (use `list` to see available targets)" % ", ".join(missing))
        seen, selected = set(), []
        for name in args.ids:
            if name not in seen:
                seen.add(name)
                selected.append(by_id[name])
        return selected
    if args.group:
        return [target for target in all_targets if target["group"] == args.group]
    if manual_targets:
        return manual_targets
    return [target for target in config_targets if target["enabled"]]


def cmd_run(args):
    config = load_config(args.config)
    targets = _select_targets(args, config)
    if not targets:
        raise SystemExit("no targets selected")
    if args.timeout:
        for target in targets:
            target["timeoutSec"] = float(args.timeout)

    if args.out:
        out_dir = Path(args.out)
        if not out_dir.is_absolute():
            out_dir = (Path.cwd() / out_dir).resolve()
    else:
        base = EVAL_DIR / "runs"
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        out_dir = base / stamp
        suffix = 2
        while out_dir.exists():
            out_dir = base / ("%s-%d" % (stamp, suffix))
            suffix += 1
    runs_dir = out_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)

    results = []
    server = StaticSiteServer(REPO_ROOT).start()
    print("serving %s at %s" % (REPO_ROOT, server.base_url))
    print("session: %s" % out_dir)
    try:
        for index, target in enumerate(targets, 1):
            print("[%d/%d] %s (%s) — collecting…" % (index, len(targets), target["id"], target["kind"]), flush=True)
            try:
                runs = collect_target(
                    target, server,
                    headless_override=args.headless,
                    runs_override=args.runs,
                    tls_override=args.tls,
                )
            except Exception as exc:  # never let one target abort the whole run
                runs = [failed_run(target, 0, target["kind"], "%s: %s" % (type(exc).__name__, exc))]
            safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", target["id"])
            run_files = []
            for run in runs:
                path = runs_dir / ("%s-run%d.json" % (safe_id, run.get("runIndex", 0)))
                path.write_text(json.dumps(run, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
                run_files.append(str(path))
            result = analyze_target(target, runs)
            result["runFiles"] = run_files
            results.append(result)
            print("      -> %s | runs ok=%d partial=%d failed=%d" % (
                VERDICT_LABELS.get(result["verdict"], result["verdict"]),
                result["runs"]["ok"], result["runs"]["partial"], result["runs"]["failed"],
            ), flush=True)
    finally:
        server.stop()

    groups = analyze_groups(results)
    for result in results:
        result.pop("_signals", None)
    summary = build_summary(results, groups, config["defaults"], utc_now_iso(), session_name=out_dir.name)
    paths = write_reports(out_dir, summary)

    print("")
    print_console_table(summary)
    print("")
    print("summary: %s" % paths["summary"])
    print("report : %s" % paths["html"])
    print("        %s" % paths["md"])
    if args.open:
        try:
            webbrowser.open(Path(paths["html"]).resolve().as_uri())
        except Exception as exc:
            print("could not open browser: %s" % exc)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="evaluate.py",
        description="External fingerprint evaluation harness (ordinary vs fingerprint browsers).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="list configured targets and availability")
    list_parser.add_argument("--config", help="targets JSON file (default: eval/targets.json)")
    list_parser.set_defaults(func=cmd_list)

    run_parser = subparsers.add_parser("run", help="collect targets, analyze, write reports")
    run_parser.add_argument("ids", nargs="*", help="target ids (default: all enabled targets)")
    run_parser.add_argument("--group", help="run every target in this group")
    run_parser.add_argument("--runs", type=int, help="override runs per target")
    headless_group = run_parser.add_mutually_exclusive_group()
    headless_group.add_argument("--headed", dest="headless", action="store_false", help="force headed mode")
    headless_group.add_argument("--headless", dest="headless", action="store_true", help="force headless mode")
    run_parser.set_defaults(headless=None)
    tls_group = run_parser.add_mutually_exclusive_group()
    tls_group.add_argument("--tls", dest="tls", action="store_true", help="capture TLS ClientHello / JA3 (default)")
    tls_group.add_argument("--no-tls", dest="tls", action="store_false", help="skip TLS capture")
    run_parser.set_defaults(tls=None)
    run_parser.add_argument("--timeout", type=float, help="override timeoutSec per target")
    run_parser.add_argument("--out", help="session directory (default: eval/runs/<UTC timestamp>)")
    run_parser.add_argument("--config", help="targets JSON file (default: eval/targets.json)")
    run_parser.add_argument("--manual", action="append", metavar="LABEL=FILE",
                            help="add a manual-import target from a copied report JSON (repeatable)")
    run_parser.add_argument("--open", action="store_true", help="open report.html in the default browser")
    run_parser.set_defaults(func=cmd_run)

    import_parser = subparsers.add_parser("import", help="copy a report JSON into a manual target's inbox")
    import_parser.add_argument("--target", required=True, help="id of a kind=manual target")
    import_parser.add_argument("--file", required=True, help="report JSON copied from test_fp.html")
    import_parser.add_argument("--config", help="targets JSON file (default: eval/targets.json)")
    import_parser.set_defaults(func=cmd_import)
    return parser


def main(argv=None):
    _setup_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SystemExit:
        raise
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
