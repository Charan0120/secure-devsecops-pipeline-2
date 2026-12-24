"""Reviewable, additive integration bundle. Never modifies a repository."""
import json
import re
import zipfile
import os
from pathlib import Path
from .model import require, identity
from .policy import DEFAULT_POLICY, validate_policy

PINS = {
    "checkout": "actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803",
    "python": "actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1",
    "node": "actions/setup-node@249970729cb0ef3589644e2896645e5dc5ba9c38",
    "upload": "actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f",
    "trivy": "aquasecurity/trivy-action@57a97c7e7821a5776cebc9bb87c984fa69cba8f1",
}
DEFAULT_CONFIG = {"repository": "example/application", "branch": "main", "language": "node", "runtime": "22",
                  "working_directory": ".", "install": "npm ci", "build": "npm run build", "test": "npm test",
                  "integration_test": "", "scanners": ["semgrep", "trivy", "checkov"], "push": True,
                  "deployment": "simulate", "policy": dict(DEFAULT_POLICY, required_scanners=["semgrep", "trivy", "checkov"])}

def validate_config(config):
    require(isinstance(config, dict) and set(config) == set(DEFAULT_CONFIG), "Invalid pipeline configuration fields")
    identity(config["repository"], config["branch"], "local-demo")
    require(config["language"] in ("node", "python"), "Choose Node.js or Python")
    require(isinstance(config["runtime"], str) and re.fullmatch(r"\d{1,2}(?:\.\d{1,2}){0,2}", config["runtime"]), "Invalid runtime version")
    directory = config["working_directory"]
    require(isinstance(directory, str) and re.fullmatch(r"[A-Za-z0-9_./-]{1,200}", directory) and not directory.startswith(("/", "-")) and ".." not in directory.split("/"), "Working directory must be a relative repository path")
    for key in ("install", "build", "test", "integration_test"):
        require(isinstance(config[key], str) and len(config[key]) <= 4000 and "${{" not in config[key] and "\x00" not in config[key], "Invalid command; GitHub expressions are not allowed")
    require(bool(config["test"].strip()), "A functional test command is required")
    require(isinstance(config["scanners"], list) and bool(config["scanners"]) and set(config["scanners"]) <= {"semgrep", "trivy", "checkov"}, "Select supported scanners")
    require(config["deployment"] in ("none", "simulate") and type(config["push"]) is bool, "Invalid trigger or deployment mode")
    policy = validate_policy(config["policy"])
    require(set(policy["required_scanners"]) <= set(config["scanners"]), "Required scanners must be selected")
    require(not policy["block_new"], "CI baseline restoration is not implemented in phase 1; block-new cannot be enabled")
    require("${{" not in config["branch"], "Branch expressions are not allowed")
    return config

def yaml_dump(value, indent=0):
    """Emit the JSON-compatible YAML subset; quote all keys and scalar strings."""
    space = " " * indent
    if isinstance(value, dict):
        if not value:
            return space + "{}\n"
        out = ""
        for key, item in value.items():
            prefix = space + json.dumps(str(key)) + ":"
            if isinstance(item, (dict, list)) and item:
                out += prefix + "\n" + yaml_dump(item, indent + 2)
            elif isinstance(item, str) and "\n" in item:
                out += prefix + " |-\n" + "\n".join(" " * (indent + 2) + line for line in item.splitlines()) + "\n"
            else:
                out += prefix + " " + json.dumps(item) + "\n"
        return out
    return "".join(space + "-\n" + yaml_dump(item, indent + 2) if isinstance(item, dict) else space + "- " + json.dumps(item) + "\n" for item in value)

def generate(config):
    c = validate_config(config)
    checkout = {"uses": PINS["checkout"], "with": {"persist-credentials": False}}
    python = {"uses": PINS["python"], "with": {"python-version": "3.11"}}
    engine = "python .securegate/engine.py"
    tests = [checkout, {"uses": PINS[c["language"]], "with": {("node-version" if c["language"] == "node" else "python-version"): c["runtime"]}}]
    for key, title in [("install", "Install dependencies"), ("build", "Build application"), ("test", "Functional tests"), ("integration_test", "Integration tests")]:
        if c[key].strip():
            tests.append({"name": title, "working-directory": c["working_directory"], "run": c[key]})
    steps = [checkout, python,
             {"name": "Initialize scanner states", "run": engine + " prepare --config .securegate/config.json --reports .securegate/reports"}]
    for scanner in c["scanners"]:
        if scanner == "trivy":
            steps.extend([
                {"name": "Trivy dependency scan", "id": "trivy", "uses": PINS["trivy"], "continue-on-error": True,
                 "with": {"scan-type": "fs", "scan-ref": ".", "scanners": "vuln", "format": "json", "output": ".securegate/reports/trivy-results.json", "exit-code": "0", "skip-dirs": ".securegate", "version": "v0.77.0"}},
                {"name": "Record Trivy execution", "if": "always()", "env": {"SCANNER_OUTCOME": "${{ steps.trivy.outcome }}"},
                 "run": engine + " mark --scanner trivy --reports .securegate/reports"}])
        else:
            version = "1.190.0" if scanner == "semgrep" else "3.4.17"
            steps.append({"name": "Run " + scanner, "continue-on-error": True, "run":
                          f"python -m venv $RUNNER_TEMP/sg-{scanner}\n"
                          f"$RUNNER_TEMP/sg-{scanner}/bin/python -m pip install {scanner}=={version}\n"
                          f"PATH=\"$RUNNER_TEMP/sg-{scanner}/bin:$PATH\" {engine} scan --scanner {scanner} --reports .securegate/reports"})
    steps.extend([
        {"name": "Normalize findings and evaluate policy", "if": "always()", "env": {"SG_REPOSITORY": "${{ github.repository }}", "SG_BRANCH": "${{ github.ref_name }}", "SG_COMMIT": "${{ github.sha }}"},
         "run": engine + " analyze --config .securegate/config.json --reports .securegate/reports --output .securegate/reports/securegate-report.json"},
        {"name": "Preserve reports even when blocked", "if": "always()", "uses": PINS["upload"],
         "with": {"name": "securegate-report", "path": ".securegate/reports/securegate-report.json", "if-no-files-found": "error", "retention-days": 30, "include-hidden-files": True}},
        {"name": "Enforce security gate", "if": "always()", "env": {"SG_COMMIT": "${{ github.sha }}"},
         "run": engine + " gate --report .securegate/reports/securegate-report.json"}])
    jobs = {"tests": {"runs-on": "ubuntu-24.04", "timeout-minutes": 20, "steps": tests},
            "security": {"runs-on": "ubuntu-24.04", "timeout-minutes": 40, "steps": steps}}
    if c["deployment"] == "simulate":
        jobs["deployment"] = {"name": "SIMULATED deployment (no infrastructure changes)", "needs": ["tests", "security"],
                              "if": "${{ success() && github.ref_type == 'branch' }}", "runs-on": "ubuntu-24.04", "timeout-minutes": 2,
                              "steps": [{"name": "Record gated commit", "env": {"APPROVED_COMMIT": "${{ github.sha }}"}, "run": "echo \"SIMULATION ONLY: approved commit $APPROVED_COMMIT\""}]}
    trigger = {"workflow_dispatch": {}}
    if c["push"]:
        trigger["push"] = {"branches": [c["branch"]]}
    workflow = {"name": "SecureGate", "on": trigger, "permissions": {"contents": "read"},
                "concurrency": {"group": "securegate-${{ github.ref }}", "cancel-in-progress": False}, "jobs": jobs}
    return "# SecureGate 0.1.0 — review before adding to your repository.\n# Never overwrite an existing workflow without approval.\n" + yaml_dump(workflow)

def bundle(config, destination):
    workflow = generate(config)
    package = Path(os.environ.get("SECUREGATE_ENGINE_SOURCE", str(Path(__file__).parent)))
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(".github/workflows/securegate.yml", workflow)
        archive.writestr(".securegate/config.json", json.dumps(config, indent=2))
        archive.writestr(".securegate/engine.py", "from securegate_engine.cli import main\nraise SystemExit(main())\n")
        for path in sorted(package.glob("*.py")):
            archive.write(path, ".securegate/securegate_engine/" + path.name)
        archive.writestr("SECUREGATE-INTEGRATION.md", "Review every file before copying into your repository. Do not overwrite an existing workflow.\n"
                          "Commit the workflow and .securegate folder together. No desktop runtime is needed in CI.\n"
                          "Deployment is a SIMULATION. Independent deployment workflows are not blocked by this job.\n"
                          "Require the tests and security checks in repository branch protection. Protect workflow and engine changes with CODEOWNERS.\n")
    return {"path": str(destination), "files": 4 + len(list(package.glob('*.py')))}
