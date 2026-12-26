# -*- coding: utf-8 -*-
"""
统一配置管理（backend/config.py）
安全规范：
  - 绝不在源码中硬编码生产密钥；未配置环境变量时自动生成高熵本地密钥文件（.secret_key）持久化复用。
  - 统一管理 SQLite 数据库路径、文件上传白名单、单文件大小上限及初始管理员引导配置。
"""

import os
import secrets
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
PROTO_DIR = BACKEND_DIR.parent
ROOT_DIR = PROTO_DIR.parent


def _load_or_create_secret(runtime_dir: Path) -> str:
    env_secret = os.environ.get("GRIDLOSS_SECRET_KEY", "").strip()
    if env_secret:
        return env_secret
    runtime_dir.mkdir(parents=True, exist_ok=True)
    key_file = runtime_dir / ".secret_key"
    if key_file.exists():
        val = key_file.read_text(encoding="utf-8").strip()
        if len(val) >= 32:
            return val
    val = secrets.token_hex(32)
    key_file.write_text(val, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return val


def _safe_env_int(name: str, default: int, min_val: int = 1) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return max(min_val, int(raw.strip()))
    except ValueError:
        return default


class AppConfig:
    def __init__(self, runtime_dir: Path | None = None):
        self.PROTO_DIR = PROTO_DIR
        self.ROOT_DIR = ROOT_DIR
        self.RUNTIME_DIR = Path(runtime_dir) if runtime_dir else (PROTO_DIR / "runtime_data")
        self.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

        self.DB_PATH = self.RUNTIME_DIR / "gridloss_platform.db"

        self.SECRET_KEY = _load_or_create_secret(self.RUNTIME_DIR)
        self.SESSION_TTL_HOURS = _safe_env_int("GRIDLOSS_SESSION_TTL_HOURS", 24, min_val=1)
        self.MAX_UPLOAD_MB = _safe_env_int("GRIDLOSS_MAX_UPLOAD_MB", 20, min_val=1)
        self.ALLOWED_EXTENSIONS = {
            ".csv", ".tsv", ".txt", ".xlsx", ".xls",
            ".json", ".jsonl", ".ndjson", ".xml", ".zip",
        }

        # 首次初始化若无管理员账户，从环境变量读取或采用本地演示引导口令（登录后建议立即改密）
        self.BOOTSTRAP_ADMIN_USER = os.environ.get("GRIDLOSS_ADMIN_USER", "admin")
        self.BOOTSTRAP_ADMIN_PASS = os.environ.get("GRIDLOSS_ADMIN_PASS", "GridLoss@2026")
