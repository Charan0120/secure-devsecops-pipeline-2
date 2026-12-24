"""SQLite snapshot history with repository/branch isolation and schema migration."""
import json
import sqlite3
from pathlib import Path
from .model import utcnow, require
from .policy import compare

class Store:
    def __init__(self, filename):
        Path(filename).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(filename, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        require(version <= 1, "Database requires a newer SecureGate version")
        if version == 0:
            self.db.executescript('''
                CREATE TABLE IF NOT EXISTS repositories (name TEXT PRIMARY KEY, branch TEXT NOT NULL, connected_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS pipeline_runs (id INTEGER PRIMARY KEY, repository TEXT NOT NULL, branch TEXT NOT NULL,
                    source_id TEXT NOT NULL, commit_sha TEXT NOT NULL, imported_at TEXT NOT NULL, report TEXT NOT NULL,
                    UNIQUE(repository, branch, source_id));
                CREATE INDEX IF NOT EXISTS runs_repo_branch ON pipeline_runs(repository,branch,id);
                CREATE TABLE IF NOT EXISTS application_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS synchronization_history (id INTEGER PRIMARY KEY, repository TEXT NOT NULL,
                    at TEXT NOT NULL, status TEXT NOT NULL, message TEXT NOT NULL);
                PRAGMA user_version=1;
            ''')
        self.db.commit()

    def close(self):
        self.db.close()

    def connect(self, repository, branch):
        with self.db:
            self.db.execute("INSERT INTO repositories VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET branch=excluded.branch",
                            (repository, branch, utcnow()))

    def disconnect(self, repository):
        with self.db:
            self.db.execute("DELETE FROM repositories WHERE name=?", (repository,))

    def save(self, report, source_id):
        require(isinstance(source_id, str) and 0 < len(source_id) <= 200, "Invalid source ID")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO pipeline_runs(repository,branch,source_id,commit_sha,imported_at,report) VALUES(?,?,?,?,?,?)",
                            (report["repository"], report["branch"], source_id, report["commit"], utcnow(), json.dumps(report)))
        return self.snapshot()

    def setting(self, key, value=None):
        require(key in ("client_id", "pipeline", "sync_minutes"), "Unknown setting")
        if value is not None:
            encoded = json.dumps(value)
            require(len(encoded) < 50000, "Setting too large")
            with self.db:
                self.db.execute("INSERT INTO application_settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, encoded))
        row = self.db.execute("SELECT value FROM application_settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def sync_log(self, repository, status, message):
        with self.db:
            self.db.execute("INSERT INTO synchronization_history(repository,at,status,message) VALUES(?,?,?,?)", (repository, utcnow(), status, message[:500]))

    def snapshot(self):
        # Run IDs supplied by GitHub sort chronologically even when imported out of order.
        rows = self.db.execute("SELECT * FROM pipeline_runs ORDER BY CASE WHEN source_id GLOB 'github:*' THEN CAST(substr(source_id,8) AS INTEGER) ELSE id END ASC").fetchall()
        runs, baselines, seen = [], {}, {}
        for row in rows:
            report = json.loads(row["report"])
            key = (row["repository"], row["branch"])
            previous = baselines.get(key)
            # The stored gate is the CI/import-time evaluation. Desktop comparisons never rewrite it.
            compare(report, previous, seen.get(key, set()))
            report.update(id=row["id"], source_id=row["source_id"], imported_at=row["imported_at"])
            runs.append(report)
            baselines[key] = report
            seen.setdefault(key, set()).update(x["fingerprint"] for x in report["findings"])
        return {"repositories": [dict(x) for x in self.db.execute("SELECT * FROM repositories ORDER BY name")],
                "runs": list(reversed(runs)), "settings": {x["key"]: json.loads(x["value"]) for x in self.db.execute("SELECT * FROM application_settings")},
                "sync": [dict(x) for x in self.db.execute("SELECT * FROM synchronization_history ORDER BY id DESC LIMIT 50")]}
