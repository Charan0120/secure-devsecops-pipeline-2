"""Bounded input validation and metadata sanitization; standard library only."""
import hashlib
import json
import re
from datetime import datetime, timezone

SCANNERS = ("semgrep", "trivy", "checkov")
STATES = {"PENDING", "RUNNING", "COMPLETED", "FAILED", "ERROR", "SKIPPED", "NOT APPLICABLE"}
SEVERITIES = {"CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO", "UNKNOWN"}
WEIGHTS = {"CRITICAL": 10, "HIGH": 7, "MEDIUM": 4, "LOW": 1, "INFO": 0, "UNKNOWN": 7}
MAX_BYTES = 20 * 1024 * 1024
MAX_FINDINGS = 20000

def utcnow():
    return datetime.now(timezone.utc).isoformat()

def safe_text(value, limit=1000):
    text = str(value or "")[:limit]
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    text = re.sub(r"(?:gh[pousr]_[\w]+|github_pat_[\w]+|AIza[\w-]+|AKIA[A-Z0-9]{16}|sk-[\w-]{15,})", "[REDACTED]", text)
    text = re.sub(r"(?i)(?:password|passwd|token|secret|api[_-]?key)\s*[:=]\s*[^\s,;]+", "credential=[REDACTED]", text)
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[EMAIL REDACTED]", text)
    text = re.sub(r"https?://[^\s]+", "[URL omitted]", text)
    return text

def read_json(path):
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("Report exceeds 20 MiB")
    return decode_json(path.read_bytes())

def decode_json(data):
    if len(data) > MAX_BYTES:
        raise ValueError("Report exceeds 20 MiB")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON property")
            result[key] = value
        return result
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Nonfinite JSON number")))

def require(condition, message):
    if not condition:
        raise ValueError(message)

def identity(repository, branch, commit):
    require(isinstance(repository, str) and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository), "Expected owner/repository")
    require(isinstance(branch, str) and 0 < len(branch) <= 200 and not re.search(r"[\x00-\x20]", branch), "Invalid branch")
    require(isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}|local-demo", commit), "Invalid commit SHA")

def fingerprint(scanner, rule, path, context=""):
    material = json.dumps([scanner, rule, path.replace("\\", "/").removeprefix("./"), context], ensure_ascii=True)
    return hashlib.sha256(material.encode()).hexdigest()

def finding(scanner, rule, path, severity, title, line=0, package="", context="", identifiers=None, evidence=None):
    original = safe_text(severity, 40).upper()
    normalized = {"ERROR": "HIGH", "WARNING": "MEDIUM", "NOTE": "LOW"}.get(original, original)
    return {"fingerprint": fingerprint(scanner, str(rule), str(path), context or package),
            "scanner": scanner, "rule": safe_text(rule, 300), "file": safe_text(path, 500),
            "line": line if type(line) is int and line >= 0 else 0, "package": safe_text(package, 200),
            "severity": normalized if normalized in SEVERITIES else "UNKNOWN", "original_severity": original,
            "title": safe_text(title), "confidence": "scanner-reported", "status": "open",
            "identifiers": [safe_text(x, 100) for x in (identifiers or [])][:30],
            "evidence": evidence or "Source excerpts omitted; inspect the original scanner report in your authorized repository."}
