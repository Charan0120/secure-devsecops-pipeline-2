"""CI-only scanner orchestration. Desktop IPC cannot invoke this module."""
import json
import os
import subprocess
import sys
from pathlib import Path
from .model import SCANNERS, require

def write_status(directory, name, state, reason=""):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "execution.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    data[name] = {"state": state, "reason": reason}
    tmp = directory / "execution.tmp"
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)

def has_iac(root):
    ignored = {".git", "node_modules", ".venv", ".securegate", "venv"}
    for base, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in ignored and not Path(base, x).is_symlink()]
        for name in files:
            path = Path(base, name)
            if path.is_symlink():
                continue
            if name.lower() == "dockerfile" or name.endswith((".tf", ".tf.json")):
                return True
            if path.suffix in (".yml", ".yaml", ".json"):
                text = path.read_text(errors="replace")[:100000] if path.stat().st_size <= 1000000 else ""
                if ("apiVersion:" in text and "kind:" in text) or "AWSTemplateFormatVersion" in text:
                    return True
    return False

def run_scanner(name, directory, root="."):
    require(os.environ.get("GITHUB_ACTIONS") == "true", "Scanners run only in GitHub Actions")
    require(name in ("semgrep", "checkov"), "Unsupported local scanner")
    directory = Path(directory).resolve()
    root = Path(root).resolve()
    if name == "checkov" and not has_iac(root):
        write_status(directory, name, "NOT APPLICABLE", "No supported IaC files detected")
        return
    output = directory / (name + "-results.json")
    output.unlink(missing_ok=True)
    write_status(directory, name, "RUNNING")
    if name == "semgrep":
        command = ["semgrep", "scan", "--config", "p/security-audit", "--json", "--output", str(output),
                   "--exclude", ".securegate", "--disable-version-check", str(root)]
    else:
        command = ["checkov", "-d", str(root), "--framework", "terraform", "dockerfile", "kubernetes", "cloudformation",
                   "--skip-path", ".securegate", "--output", "json", "--compact", "--quiet", "--soft-fail"]
    try:
        # No shell interpolation; scanner logs may contain secrets, so they are not persisted.
        if name == "checkov":
            with output.open("wb") as stream:
                done = subprocess.run(command, stdout=stream, stderr=subprocess.DEVNULL, timeout=900, check=False)
        else:
            done = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=900, check=False)
        write_status(directory, name, "COMPLETED" if done.returncode == 0 else "FAILED",
                     "" if done.returncode == 0 else "Scanner process returned nonzero exit code")
    except (OSError, subprocess.TimeoutExpired):
        write_status(directory, name, "ERROR", "Scanner unavailable or timed out")
