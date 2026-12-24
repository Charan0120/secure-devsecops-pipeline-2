"""Deterministic gate: missing coverage never means approval."""
from .model import SCANNERS, WEIGHTS, require

DEFAULT_POLICY = {"required_scanners": ["semgrep", "trivy"], "block_severities": ["CRITICAL", "HIGH", "UNKNOWN"],
                  "allow_not_applicable": ["checkov"], "block_new": False}

def validate_policy(policy):
    require(isinstance(policy, dict) and set(policy) == set(DEFAULT_POLICY), "Invalid policy fields")
    for key in ("required_scanners", "block_severities", "allow_not_applicable"):
        require(isinstance(policy[key], list) and len(policy[key]) <= 8, "Invalid policy list")
    require(bool(policy["required_scanners"]) and set(policy["required_scanners"]) <= set(SCANNERS), "Select at least one supported required scanner")
    require(set(policy["allow_not_applicable"]) <= {"checkov"}, "Only Checkov may be not applicable")
    require(set(policy["block_severities"]) <= set(WEIGHTS), "Invalid severity")
    require(type(policy["block_new"]) is bool, "Invalid new-finding policy")
    return policy

def evaluate(report, policy=None):
    policy = validate_policy(policy or DEFAULT_POLICY)
    reasons, pending = [], False
    for name in policy["required_scanners"]:
        scan = report["scanners"].get(name, {"state": "ERROR"})
        state = scan["state"]
        if state == "COMPLETED":
            continue
        if state == "NOT APPLICABLE" and name in policy["allow_not_applicable"] and scan.get("reason") == "No supported IaC files detected":
            continue
        pending |= state in ("PENDING", "RUNNING")
        reasons.append(f"{name}: required coverage is {state}")
    if reasons:
        return {"decision": "PENDING" if pending else "ERROR", "reasons": reasons, "commit": report["commit"]}
    for row in report["findings"]:
        if row["severity"] in policy["block_severities"]:
            reasons.append(f"{row['severity']}: {row['rule']}")
    if policy["block_new"]:
        if not report.get("comparison_available"):
            return {"decision": "ERROR", "reasons": ["A comparable baseline is required for block-new policy"], "commit": report["commit"]}
        if any(x.get("change") == "new" for x in report["findings"]):
            reasons.append("New vulnerabilities detected")
    return {"decision": "BLOCKED" if reasons else "APPROVED", "reasons": reasons[:100], "commit": report["commit"]}

def compare(current, previous=None, earlier_fingerprints=None):
    require(previous is None or (previous["repository"], previous["branch"]) == (current["repository"], current["branch"]), "Cross-repository or cross-branch baseline rejected")
    old = {x["fingerprint"]: x for x in previous["findings"] + previous.get("unresolved", [])} if previous else {}
    seen = set(earlier_fingerprints or [])
    for row in current["findings"]:
        key = row["fingerprint"]
        row["change"] = "existing" if key in old else "recurring" if key in seen else "new" if previous else "unbaselined"
        row["severity_changed"] = key in old and old[key]["severity"] != row["severity"]
    present = {x["fingerprint"] for x in current["findings"]}
    current["fixed"] = [dict(x, change="fixed") for key, x in old.items() if key not in present
                        and current["scanners"].get(x["scanner"], {}).get("state") == "COMPLETED"]
    current["unresolved"] = [dict(x, change="coverage unknown") for key, x in old.items() if key not in present
                             and current["scanners"].get(x["scanner"], {}).get("state") != "COMPLETED"]
    current["coverage_changes"] = [name for name in SCANNERS if previous and current["scanners"].get(name, {}).get("state") != previous["scanners"].get(name, {}).get("state")]
    current["comparison_available"] = previous is not None
    return current
