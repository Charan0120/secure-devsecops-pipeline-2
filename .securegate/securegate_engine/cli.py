import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from .model import identity, read_json, require
from .policy import evaluate
from .reports import analyze, read_artifact, validate_report
from .storage import Store
from .workflow import generate, bundle, DEFAULT_CONFIG

def rpc(request, database):
    require(isinstance(request, dict), "Invalid request")
    op, args = request.get("op"), request.get("args", {})
    require(isinstance(args, dict), "Invalid arguments")
    db = Store(database)
    try:
        if op == "snapshot":
            return db.snapshot()
        if op == "connect":
            identity(args["repository"], args["branch"], "local-demo")
            db.connect(args["repository"], args["branch"])
            return db.snapshot()
        if op == "disconnect":
            db.disconnect(args["repository"])
            return db.snapshot()
        if op == "setting":
            return db.setting(args["key"], args.get("value"))
        if op == "sync_log":
            db.sync_log(args["repository"], args["status"], args["message"])
            return True
        if op == "preview":
            return {"yaml": generate(args["config"])}
        if op == "bundle":
            return bundle(args["config"], args["destination"])
        if op == "import_archive":
            report = read_artifact(args["path"], args.get("expected"))
            source_id = args["source_id"]
            if source_id == "manual":
                source_id = "manual:" + hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
            return db.save(report, source_id)
        if op == "import_legacy":
            report = analyze(args["directory"], args["repository"], args["branch"], "local-demo")
            report["source"] = "historical Aura reports (not a fresh scan)"
            db.connect(args["repository"], args["branch"])
            return db.save(report, "legacy:" + hashlib.sha256(json.dumps(report["findings"], sort_keys=True).encode()).hexdigest())
        if op == "demo":
            # Packaged sanitized metadata, derived from the user's original reports.
            report = validate_report(read_json(Path(args["path"])))
            report["source"] = "historical Aura reports (not a fresh scan)"
            db.connect(report["repository"], report["branch"])
            return db.save(report, "aura-audit-v1")
        raise ValueError("Unknown operation")
    finally:
        db.close()

def main(argv=None):
    parser = argparse.ArgumentParser(prog="securegate-engine")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("rpc"); p.add_argument("--db", required=True)
    p = sub.add_parser("prepare"); p.add_argument("--config", required=True); p.add_argument("--reports", required=True)
    p = sub.add_parser("scan"); p.add_argument("--scanner", required=True); p.add_argument("--reports", required=True)
    p = sub.add_parser("mark"); p.add_argument("--scanner", choices=["trivy"], required=True); p.add_argument("--reports", required=True)
    p = sub.add_parser("analyze"); p.add_argument("--config", required=True); p.add_argument("--reports", required=True); p.add_argument("--output", required=True)
    p = sub.add_parser("gate"); p.add_argument("--report", required=True)
    p = sub.add_parser("bundle"); p.add_argument("--config", required=True); p.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "rpc":
            raw = sys.stdin.buffer.read(2 * 1024 * 1024 + 1)
            require(len(raw) <= 2 * 1024 * 1024, "IPC request too large")
            result = rpc(json.loads(raw), args.db)
            print(json.dumps({"ok": True, "data": result}, ensure_ascii=True))
        elif args.command == "prepare":
            from .runner import write_status
            c = read_json(Path(args.config))
            # Old checked-in files must never substitute for this execution's reports.
            directory = Path(args.reports)
            directory.mkdir(parents=True, exist_ok=True)
            for filename in ("semgrep-results.json", "trivy-results.json", "checkov-results.json", "checkov-results.sarif", "securegate-report.json"):
                (directory / filename).unlink(missing_ok=True)
            for name in ("semgrep", "trivy", "checkov"):
                write_status(args.reports, name, "PENDING" if name in c["scanners"] else "SKIPPED")
        elif args.command == "scan":
            from .runner import run_scanner
            run_scanner(args.scanner, args.reports)
        elif args.command == "mark":
            from .runner import write_status
            write_status(args.reports, args.scanner, "COMPLETED" if os.environ.get("SCANNER_OUTCOME") == "success" else "ERROR", "Action outcome recorded")
        elif args.command == "analyze":
            c = read_json(Path(args.config))
            report = analyze(args.reports, os.environ["SG_REPOSITORY"], os.environ["SG_BRANCH"], os.environ["SG_COMMIT"], c["policy"])
            Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
        elif args.command == "gate":
            report = validate_report(read_json(Path(args.report)))
            require(report["commit"] == os.environ.get("SG_COMMIT"), "Gate commit does not match the deployed commit")
            gate = evaluate(report, report["policy"])
            print(json.dumps(gate))
            return 0 if gate["decision"] == "APPROVED" else 1
        elif args.command == "bundle":
            print(json.dumps(bundle(read_json(Path(args.config)), args.output)))
        return 0
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, RecursionError) as error:
        # Do not leak scanner contents, paths, tokens or exception request bodies.
        message = str(error) if isinstance(error, ValueError) else "Operation failed: invalid input or unavailable resource"
        print(json.dumps({"ok": False, "error": message[:500]}))
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
