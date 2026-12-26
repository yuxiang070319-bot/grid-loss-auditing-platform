# -*- coding: utf-8 -*-
"""
SQLite 持久化存储层（backend/db.py）
包含 5 张核心业务与运维表：
  1. users       — 平台账号与 RBAC 角色（admin / engineer / viewer）
  2. sessions    — 登录令牌会话表（支持过期清理与主动注销）
  3. api_keys    — 外部系统（TTU / 采集前置机 / 主站）接入凭证表（仅存 SHA-256 哈希）
  4. datasets    — 上传/推送接入的台区与用户实测数据集表（含解析汇总 JSON 与持久化原始载荷）
  5. audit_logs  — 全链路审计与维护日志表（登录、上传、接口调用、拦截告警、账号维护）
"""

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from werkzeug.security import generate_password_hash


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# 进程内按数据库绝对路径复用的可重入写锁表，防止同一 DB 文件多实例并发写冲突
_DB_LOCKS_GUARD = threading.Lock()
_DB_WRITE_LOCKS: Dict[str, threading.RLock] = {}


def _get_db_lock(db_path: Path) -> threading.RLock:
    key = str(db_path.resolve())
    with _DB_LOCKS_GUARD:
        lock = _DB_WRITE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _DB_WRITE_LOCKS[key] = lock
        return lock


class Database:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._write_lock = _get_db_lock(self.db_path)
        self._wal_initialized = False
        self._ensure_wal_mode()

    @property
    def write_lock(self) -> threading.RLock:
        return self._write_lock

    def _open_connection(self, readonly: bool = False) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=15.0,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 10000;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA cache_size = -16000;")
        conn.execute("PRAGMA temp_store = MEMORY;")
        if readonly:
            conn.execute("PRAGMA query_only = ON;")
        return conn

    def _ensure_wal_mode(self) -> None:
        with self._write_lock:
            if self._wal_initialized:
                return
            conn = self._open_connection()
            try:
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.execute("PRAGMA synchronous = NORMAL;")
                conn.execute("PRAGMA busy_timeout = 10000;")
                conn.execute("PRAGMA cache_size = -16000;")
                conn.commit()
                self._wal_initialized = True
            finally:
                conn.close()

    @contextmanager
    def connect(self, readonly: bool = False):
        """
        获取 SQLite 连接上下文：
        - 默认（readonly=False）受进程内 threading.RLock 保护，串行化关键写事务，
          结合 WAL + busy_timeout=10000 彻底杜绝高并发下 `database is locked`。
        - 明确只读查询可传 readonly=True，利用 WAL 并发无锁读提升高并发吞吐。
        """
        if readonly:
            conn = self._open_connection(readonly=True)
            try:
                yield conn
            finally:
                conn.close()
            return

        with self._write_lock:
            conn = self._open_connection(readonly=False)
            try:
                if not self._wal_initialized:
                    conn.execute("PRAGMA journal_mode = WAL;")
                    self._wal_initialized = True
                conn.execute("BEGIN IMMEDIATE;")
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                conn.close()

    @contextmanager
    def write_transaction(self):
        """显式写事务上下文（等价于 connect(readonly=False) + IMMEDIATE 锁升级）。"""
        with self._write_lock:
            conn = self._open_connection(readonly=False)
            try:
                if not self._wal_initialized:
                    conn.execute("PRAGMA journal_mode = WAL;")
                    self._wal_initialized = True
                conn.execute("BEGIN IMMEDIATE;")
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                conn.close()

    def get_pragma_status(self) -> Dict[str, Any]:
        with self.connect(readonly=True) as conn:
            jm = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            sync = conn.execute("PRAGMA synchronous;").fetchone()[0]
            bt = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
            cs = conn.execute("PRAGMA cache_size;").fetchone()[0]
        return {
            "journal_mode": str(jm).lower(),
            "synchronous": int(sync),
            "busy_timeout_ms": int(bt),
            "cache_size_kb": int(cs),
        }

    def init_schema(self, admin_user: str, admin_pass: str) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin', 'engineer', 'viewer')),
                    display_name TEXT NOT NULL DEFAULT '',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    last_login_at TEXT
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS api_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    key_prefix TEXT NOT NULL,
                    key_hash TEXT UNIQUE NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'ingest,audit',
                    created_by INTEGER NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT,
                    FOREIGN KEY(created_by) REFERENCES users(id)
                );

                CREATE TABLE IF NOT EXISTS datasets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    source_type TEXT NOT NULL CHECK(source_type IN ('file_upload', 'webhook_push', 'builtin')),
                    file_ext TEXT NOT NULL DEFAULT '',
                    area_id TEXT NOT NULL DEFAULT 'CUSTOM',
                    record_count INTEGER NOT NULL DEFAULT 0,
                    uploaded_by TEXT NOT NULL,
                    summary_json TEXT NOT NULL,
                    records_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'OK',
                    detail_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                """
            )
            # 引导创建默认管理员（仅当系统尚无任何账号时）
            cur = conn.execute("SELECT COUNT(*) AS cnt FROM users")
            if cur.fetchone()["cnt"] == 0:
                conn.execute(
                    """
                    INSERT INTO users (username, password_hash, role, display_name, is_active, created_at)
                    VALUES (?, ?, 'admin', '系统管理员', 1, ?)
                    """,
                    (admin_user, generate_password_hash(admin_pass, method="pbkdf2:sha256"), utc_now_iso()),
                )

    def log_audit(self, actor: str, action: str, target: str = "", status: str = "OK", detail: Optional[Dict[str, Any]] = None) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (actor, action, target, status, detail_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (actor, action, target, status, json.dumps(detail or {}, ensure_ascii=False), utc_now_iso()),
            )

    def query_logs(self, limit: int = 50, action: Optional[str] = None) -> List[Dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self.connect(readonly=True) as conn:
            if action:
                rows = conn.execute(
                    "SELECT * FROM audit_logs WHERE action = ? ORDER BY id DESC LIMIT ?",
                    (action, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            try:
                item["detail"] = json.loads(item.pop("detail_json", "{}"))
            except Exception:
                item["detail"] = {}
            out.append(item)
        return out
