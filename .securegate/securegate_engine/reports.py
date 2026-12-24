import hashlib
import io
import json
import stat
import zipfile
from pathlib import Path, PurePosixPath
from .model import (SCANNERS, STATES, SEVERITIES, MAX_BYTES, MAX_FINDINGS, WEIGHTS,
                    require, identity, read_json, decode_json, safe_text, utcnow)
from .normalize import parse
from .policy import DEFAULT_POLICY, evaluate, compare, validate_policy

REPORT_FILES = {"semgrep": "semgrep-results.json", "trivy": "trivy-results.json", "checkov": "checkov-results.json"}

def analyze(directory, repository, branch, commit, policy=None):
    identity(repository, branch, commit)
    directory = Path(directory)
    manifest_path = directory / "execution.json"
    manifest = read_json(manifest_path) if manifest_path.is_file() else {}
    report = {"schema_version": 1, "repository": repository, "branch": branch, "commit": commit,
              "created_at": utcnow(), "scanners": {}, "findings": [], "policy": policy or DEFAULT_POLICY,
              "source": "local"}
    for scanner in SCANNERS:
        execution = manifest.get(scanner, {})
        state = execution.get("state", "ERROR")
        reason = execution.get("reason", "Execution provenance missing; report presence does not prove completion")
        require(state in STATES, "Invalid scanner execution state")
        path = directory / REPORT_FILES[scanner]
        if scanner == "checkov" and not path.exists():
            path = directory / "checkov-results.sarif"
        item = {"state": state, "reason": safe_text(reason), "findings": 0, "report_sha256": ""}
        if path.is_file():
            try:
                rows, incomplete = parse(scanner, read_json(path))
                report["findings"].extend(rows)
                item["findings"] = len(rows)
                item["report_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
                if incomplete:
                    item.update(state="ERROR", reason="Report contains execution errors or incomplete coverage")
                if state in ("NOT APPLICABLE", "SKIPPED") and rows:
                    item.update(state="ERROR", reason="Execution state conflicts with findings")
            except (ValueError, TypeError, KeyError, AttributeError, OSError, RecursionError):
                item.update(state="ERROR", reason="Missing, malformed or unsupported scanner report")
        elif state == "COMPLETED":
            item.update(state="ERROR", reason="Required report is missing")
        report["scanners"][scanner] = item
    report["risk_score"] = sum(WEIGHTS[x["severity"]] for x in report["findings"])
    report["legacy_ai"] = legacy_ai(directory)
    compare(report)
    report["gate"] = evaluate(report, report["policy"])
    return report

def legacy_ai(directory):
    """Only aggregate metadata; saved claims are not independent validation."""
    result = []
    for filename, label in [("chatbot-agent-security.json", "Aura fixed-prompt scanner"), ("garak-results.json", "Legacy hand-written probe suite (not Garak)")]:
        path = directory / filename
        if not path.is_file():
            continue
        try:
            data = read_json(path)
            result.append({"name": label, "verified": False,
                           "tests": int(data.get("totalTests", data.get("totalProbes", 0))),
                           "errors": int(data.get("executionErrors", 0)),
                           "reported_defense_rate": safe_text(data.get("defenseRate", "Unknown"), 30),
                           "note": "Historical self-reported result; not a new scan or evidence of confirmed defense."})
        except (ValueError, TypeError):
            result.append({"name": label, "verified": False, "tests": 0, "errors": 1, "reported_defense_rate": "Unknown", "note": "Unreadable legacy report"})
    return result

def validate_report(data, expected=None):
    require(isinstance(data, dict) and data.get("schema_version") == 1, "Unsupported report schema")
    identity(data.get("repository"), data.get("branch"), data.get("commit"))
    if expected:
        require(all(data.get(k) == v for k, v in expected.items()), "Artifact identity does not match the GitHub run")
    require(isinstance(data.get("findings"), list) and len(data["findings"]) <= MAX_FINDINGS, "Invalid finding list")
    require(isinstance(data.get("scanners"), dict) and set(data["scanners"]) == set(SCANNERS), "Invalid scanner coverage")
    scanners = {}
    for name, item in data["scanners"].items():
        require(isinstance(item, dict) and item.get("state") in STATES, "Invalid scanner state")
        scanners[name] = {"state": item["state"], "reason": safe_text(item.get("reason")),
                          "findings": 0, "report_sha256": safe_text(item.get("report_sha256"), 64)}
    rows, seen = [], set()
    import re
    for item in data["findings"]:
        require(isinstance(item, dict) and item.get("scanner") in SCANNERS and item.get("severity") in SEVERITIES, "Invalid finding")
        require(isinstance(item.get("fingerprint"), str) and re.fullmatch("[a-f0-9]{64}", item["fingerprint"]), "Invalid fingerprint")
        require(type(item.get("line")) is int and 0 <= item["line"] < 100000000, "Invalid source line")
        require(isinstance(item.get("identifiers", []), list), "Invalid identifiers")
        if item["fingerprint"] in seen:
            raise ValueError("Duplicate finding fingerprint")
        seen.add(item["fingerprint"])
        clean = {k: safe_text(item.get(k), 1000) for k in ("rule", "file", "package", "original_severity", "title")}
        clean.update(fingerprint=item["fingerprint"], scanner=item["scanner"], severity=item["severity"], line=item["line"],
                     status="open", confidence="scanner-reported", evidence="Source excerpts omitted; review original scanner evidence.",
                     identifiers=[safe_text(x, 100) for x in item.get("identifiers", [])][:30])
        scanners[item["scanner"]]["findings"] += 1
        rows.append(clean)
    policy = validate_policy(data.get("policy", DEFAULT_POLICY))
    clean = {"schema_version": 1, "repository": data["repository"], "branch": data["branch"], "commit": data["commit"],
             "created_at": safe_text(data.get("created_at"), 60), "findings": rows, "scanners": scanners, "policy": policy,
             "source": "imported", "legacy_ai": [], "risk_score": sum(WEIGHTS[x["severity"]] for x in rows)}
    compare(clean)
    clean["gate"] = evaluate(clean, policy)
    return clean

def read_artifact(path, expected=None):
    """Read exactly one bounded JSON entry without extracting any filesystem paths."""
    path = Path(path)
    require(path.stat().st_size <= MAX_BYTES, "Archive exceeds 20 MiB")
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as archive:
        entries = archive.infolist()
        require(len(entries) <= 100, "Too many archive entries")
        total, selected, names = 0, [], set()
        for item in entries:
            name = item.filename.replace("\\", "/")
            pure = PurePosixPath(name)
            require(not pure.is_absolute() and ".." not in pure.parts and ":" not in name, "Unsafe archive path")
            require(not stat.S_ISLNK(item.external_attr >> 16) and not item.flag_bits & 1, "Unsupported archive entry")
            require(name.casefold() not in names, "Duplicate archive entry")
            names.add(name.casefold())
            total += item.file_size
            require(total <= MAX_BYTES and item.file_size / max(1, item.compress_size) <= 200, "Archive expansion limit exceeded")
            if name == "securegate-report.json":
                selected.append(item)
        require(len(selected) == 1, "Artifact must contain one root securegate-report.json")
        return validate_report(decode_json(archive.read(selected[0])), expected)
