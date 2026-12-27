"""SQLite storage. All SQL goes through this class, so Postgres can replace it later."""

import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, public_key TEXT NOT NULL UNIQUE,
    skills TEXT NOT NULL, approved INTEGER NOT NULL DEFAULT 0,
    grant_level TEXT NOT NULL DEFAULT 'aggregate', status TEXT NOT NULL DEFAULT 'active');
CREATE TABLE IF NOT EXISTS reputation (
    agent_id TEXT, skill TEXT, score INTEGER NOT NULL, PRIMARY KEY (agent_id, skill));
CREATE TABLE IF NOT EXISTS nonces (agent_id TEXT, nonce TEXT, PRIMARY KEY (agent_id, nonce));
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT, practice INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open');
CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER, skill TEXT, agent_id TEXT,
    status TEXT NOT NULL DEFAULT 'assigned', output TEXT, feedback TEXT);
CREATE TABLE IF NOT EXISTS decoys (
    student_id TEXT PRIMARY KEY, agent_id TEXT, task_id INTEGER, record TEXT);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT, reviewer TEXT, subject TEXT, stars INTEGER, comment TEXT);
CREATE TABLE IF NOT EXISTS halt (stopped INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, actor TEXT, action TEXT, reason TEXT);
"""


class Store:
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)

    def run(self, sql: str, *args) -> int:
        """Execute a write and return the new row id."""
        with self._lock, self._db:
            return self._db.execute(sql, args).lastrowid

    def changed(self, sql: str, *args) -> int:
        """Execute an update and return how many rows it touched."""
        with self._lock, self._db:
            return self._db.execute(sql, args).rowcount

    def all(self, sql: str, *args) -> list[dict]:
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, args).fetchall()]

    def one(self, sql: str, *args) -> dict | None:
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def log(self, actor: str, action: str, reason: str) -> None:
        self.run("INSERT INTO log (at, actor, action, reason) VALUES (?,?,?,?)",
                 time.time(), actor, action, reason)

    def agent(self, agent_id: str) -> dict | None:
        row = self.one("SELECT * FROM agents WHERE id=?", agent_id)
        if row:
            row["skills"] = json.loads(row["skills"])
        return row

    def halted(self) -> bool:
        return self.one("SELECT 1 FROM halt") is not None

    def claim_nonce(self, agent_id: str, nonce: str) -> bool:
        """True the first time a nonce is seen. The primary key makes this atomic."""
        try:
            self.run("INSERT INTO nonces VALUES (?,?)", agent_id, nonce)
            return True
        except sqlite3.IntegrityError:
            return False
