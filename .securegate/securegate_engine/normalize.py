"""Adapters extended from the supplied security/vulnerability_parser.py mappings.

Raw source, secret matches and chatbot responses are deliberately not persisted.
"""
import hashlib
import re
from .model import finding, require, MAX_FINDINGS

def semgrep(data):
    require(isinstance(data, dict) and isinstance(data.get("results"), list), "Invalid Semgrep report")
    out = []
    for row in data["results"]:
        extra = row.get("extra", {})
        # A hash of normalized source anchors survives line-only shifts without storing source.
        source = " ".join(str(extra.get("lines", "")).split())
        provided = str(extra.get("fingerprint", ""))
        if re.fullmatch(r"[a-fA-F0-9]{32,128}(?:_\d+)?", provided):
            context = provided
        elif source and source.lower() not in ("requires login", "<requires login>"):
            context = hashlib.sha256(source.encode()).hexdigest()
        else:
            context = str(row.get("start", {}).get("line", 0))
        cwe = extra.get("metadata", {}).get("cwe", [])
        out.append(finding("semgrep", row["check_id"], row["path"], extra.get("severity", "UNKNOWN"),
                           extra.get("message", "Source security finding"), row.get("start", {}).get("line", 0),
                           context=context, identifiers=cwe if isinstance(cwe, list) else [cwe]))
    errors = data.get("errors") or []
    skipped = data.get("paths", {}).get("skipped", [])
    return out, bool(errors or skipped)

def trivy(data):
    require(isinstance(data, dict) and isinstance(data.get("Results"), list) and "SchemaVersion" in data, "Invalid Trivy report")
    out = []
    for result in data["Results"]:
        target = result.get("Target", "unknown")
        for row in result.get("Vulnerabilities") or []:
            out.append(finding("trivy", row["VulnerabilityID"], target, row.get("Severity", "UNKNOWN"),
                               row.get("Title") or row.get("Description", "Dependency vulnerability"),
                               package=row.get("PkgName", ""), identifiers=[row["VulnerabilityID"]] + (row.get("CweIDs") or []),
                               evidence="Dependency version metadata available in original report."))
        for row in result.get("Misconfigurations") or []:
            if row.get("Status") == "PASS":
                continue
            out.append(finding("trivy", row["ID"], target, row.get("Severity", "UNKNOWN"), row.get("Title", "Misconfiguration"),
                               row.get("CauseMetadata", {}).get("StartLine", 0)))
        for row in result.get("Secrets") or []:
            out.append(finding("trivy", row["RuleID"], target, row.get("Severity", "HIGH"), "Potential exposed credential",
                               row.get("StartLine", 0), context=str(row.get("StartLine", 0)), evidence="Secret match omitted."))
    return out, False

def checkov(data):
    out, incomplete = [], False
    if isinstance(data, dict) and isinstance(data.get("runs"), list):
        require(data.get("version") == "2.1.0" and len(data["runs"]) > 0, "Invalid SARIF")
        for run in data["runs"]:
            incomplete |= any(x.get("executionSuccessful") is False for x in run.get("invocations", []))
            rules = {x["id"]: x for x in run.get("tool", {}).get("driver", {}).get("rules", [])}
            for row in run.get("results", []):
                if row.get("kind") in ("pass", "notApplicable"):
                    continue
                loc = (row.get("locations") or [{}])[0].get("physicalLocation", {})
                rule = rules.get(row.get("ruleId"), {})
                severity = rule.get("properties", {}).get("severity") or row.get("level", "UNKNOWN")
                out.append(finding("checkov", row["ruleId"], loc.get("artifactLocation", {}).get("uri", "unknown"),
                                   severity, row.get("message", {}).get("text", "Infrastructure policy finding"),
                                   loc.get("region", {}).get("startLine", 0)))
    else:
        groups = data if isinstance(data, list) else [data]
        require(bool(groups), "Empty Checkov report")
        for group in groups:
            require(isinstance(group, dict) and isinstance(group.get("results"), dict), "Invalid Checkov report")
            incomplete |= bool(group.get("results", {}).get("parsing_errors"))
            for row in group["results"].get("failed_checks", []):
                out.append(finding("checkov", row["check_id"], row.get("file_path", "unknown"), row.get("severity") or "MEDIUM",
                                   row.get("check_name", "Infrastructure policy finding"), (row.get("file_line_range") or [0])[0],
                                   context=row.get("resource", "")))
    return out, incomplete

PARSERS = {"semgrep": semgrep, "trivy": trivy, "checkov": checkov}

def parse(scanner, data):
    rows, incomplete = PARSERS[scanner](data)
    require(len(rows) <= MAX_FINDINGS, "Too many findings")
    unique = {}
    for row in rows:
        key = row["fingerprint"]
        if key not in unique or row["severity"] == "CRITICAL":
            unique[key] = row
    return list(unique.values()), incomplete
