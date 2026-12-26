# -*- coding: utf-8 -*-
"""
认证、会话、RBAC 角色控制与外部系统 API Key 接入鉴权层（backend/auth.py）
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Dict, Optional, Tuple
from flask import current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from .db import Database, utc_now_iso


def sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class AuthService:
    def __init__(self, db: Database, session_ttl_hours: int = 24):
        self.db = db
        self.session_ttl_hours = session_ttl_hours

    def authenticate_user(self, username: str, password: str) -> Optional[Tuple[str, Dict]]:
        uname = (username or "").strip()
        if not uname or not isinstance(password, str) or not password:
            return None
        # 先无锁读取用户哈希，在写锁外完成 PBKDF2 校验，避免高并发登录阻塞 SQLite 写锁
        with self.db.connect(readonly=True) as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE username = ? AND is_active = 1",
                (uname,),
            ).fetchone()
        if not row or not check_password_hash(row["password_hash"], password):
            return None

        raw_token = "glt_" + secrets.token_urlsafe(32)
        tok_hash = sha256_hex(raw_token)
        now = datetime.now(timezone.utc)
        exp = (now + timedelta(hours=self.session_ttl_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        now_s = now.strftime("%Y-%m-%dT%H:%M:%SZ")

        with self.db.connect() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now_s,))
            conn.execute(
                "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (tok_hash, row["id"], now_s, exp),
            )
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now_s, row["id"]))

        user_info = {
            "id": row["id"],
            "username": row["username"],
            "role": row["role"],
            "display_name": row["display_name"],
            "expires_at": exp,
        }
        self.db.log_audit(uname, "AUTH_LOGIN", target="session", status="OK")
        return raw_token, user_info

    def verify_session_token(self, raw_token: str) -> Optional[Dict]:
        if not raw_token:
            return None
        tok_hash = sha256_hex(raw_token)
        now_s = utc_now_iso()
        with self.db.connect(readonly=True) as conn:
            row = conn.execute(
                """
                SELECT u.id, u.username, u.role, u.display_name, s.expires_at
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ? AND u.is_active = 1 AND s.expires_at > ?
                """,
                (tok_hash, now_s),
            ).fetchone()
        return dict(row) if row else None

    def revoke_session_token(self, raw_token: str) -> None:
        if not raw_token:
            return
        with self.db.connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (sha256_hex(raw_token),))

    def create_user(self, username: str, password: str, role: str, display_name: str, actor: str) -> Dict:
        username = (username or "").strip()
        if not username or not isinstance(password, str) or len(password) < 6:
            raise ValueError("用户名不能为空，且密码长度不得少于 6 位")
        if role not in ("admin", "engineer", "viewer"):
            raise ValueError("角色必须为 admin / engineer / viewer 之一")
        now_s = utc_now_iso()
        pwd_hash = generate_password_hash(password, method="pbkdf2:sha256")
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO users (username, password_hash, role, display_name, is_active, created_at)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (username, pwd_hash, role, display_name or username, now_s),
            )
            uid = cur.lastrowid
        self.db.log_audit(actor, "USER_CREATE", target=username, detail={"role": role})
        return {"id": uid, "username": username, "role": role, "display_name": display_name or username, "created_at": now_s}

    def change_password(
        self,
        user_id: int,
        username: str,
        old_password: str,
        new_password: str,
        keep_token: Optional[str] = None,
    ) -> bool:
        if not isinstance(old_password, str) or not isinstance(new_password, str) or len(new_password) < 6:
            raise ValueError("新密码长度不得少于 6 位")
        with self.db.connect(readonly=True) as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row or not check_password_hash(row["password_hash"], old_password):
            return False
        new_hash = generate_password_hash(new_password, method="pbkdf2:sha256")
        keep_hash = sha256_hex(keep_token) if keep_token else None
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (new_hash, user_id),
            )
            # 改密后立即吊销该用户其他终端历史会话，防止旧令牌继续有效
            if keep_hash:
                conn.execute(
                    "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                    (user_id, keep_hash),
                )
            else:
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        self.db.log_audit(username, "PASSWORD_CHANGE", target=username, status="OK")
        return True

    def create_api_key(self, name: str, scope: str, created_by_id: int, actor: str) -> Dict:
        allowed_scopes = {"ingest", "audit"}
        parsed_scopes = [s.strip().lower() for s in (scope or "").split(",") if s.strip()]
        if not parsed_scopes or any(s not in allowed_scopes for s in parsed_scopes):
            raise ValueError("API Key 权限 scope 仅允许 ingest、audit 或其逗号组合")
        norm_scope = ",".join(dict.fromkeys(parsed_scopes))
        raw_key = "glk_" + secrets.token_urlsafe(28)
        prefix = raw_key[:10]
        now_s = utc_now_iso()
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO api_keys (name, key_prefix, key_hash, scope, created_by, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (name.strip() or "外部接入凭证", prefix, sha256_hex(raw_key), norm_scope, created_by_id, now_s),
            )
            kid = cur.lastrowid
        self.db.log_audit(actor, "APIKEY_CREATE", target=name, detail={"key_id": kid, "scope": norm_scope})
        return {
            "id": kid,
            "name": name,
            "key_prefix": prefix,
            "api_key": raw_key,  # 仅在创建时返回一次明文，库内仅存哈希
            "scope": norm_scope,
            "created_at": now_s,
        }

    def verify_api_key(self, raw_key: str, required_scope: str = "ingest") -> Optional[Dict]:
        if not raw_key:
            return None
        kh = sha256_hex(raw_key.strip())
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM api_keys WHERE key_hash = ? AND is_active = 1",
                (kh,),
            ).fetchone()
            if not row:
                return None
            scopes = {s.strip() for s in row["scope"].split(",") if s.strip()}
            if required_scope and required_scope not in scopes and "*" not in scopes:
                return None
            conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (utc_now_iso(), row["id"]))
            return dict(row)

    def revoke_api_key(
        self,
        key_id: int,
        actor: str,
        requester_id: Optional[int] = None,
        is_admin: bool = True,
    ) -> str:
        with self.db.connect() as conn:
            row = conn.execute("SELECT id, created_by FROM api_keys WHERE id = ?", (key_id,)).fetchone()
            if not row:
                return "not_found"
            if (not is_admin) and requester_id is not None and row["created_by"] != requester_id:
                return "forbidden"
            conn.execute("UPDATE api_keys SET is_active = 0 WHERE id = ?", (key_id,))
        self.db.log_audit(actor, "APIKEY_REVOKE", target=str(key_id))
        return "ok"


def extract_bearer_token() -> str:
    auth_hdr = request.headers.get("Authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return request.cookies.get("gridloss_token", "").strip()


def require_auth(roles: Optional[Tuple[str, ...]] = None, allow_api_key_scope: Optional[str] = None):
    """统一鉴权装饰器：支持前端登录 Bearer Token 与外部系统 X-API-Key 双轨接入。"""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            auth_svc: AuthService = current_app.extensions["auth_service"]
            auth_hdr = request.headers.get("Authorization", "").strip()
            has_api_key_hdr = "X-API-Key" in request.headers
            raw_api_key = request.headers.get("X-API-Key", "").strip()

            # 若调用方显式传了 X-API-Key（即使为空值）且未传 Authorization Bearer 头，则严格仅走 API-Key 校验，
            # 严禁静默回退到浏览器 Cookie，避免吊销或无效的 API-Key 误借本地会话绕过拦截。
            if has_api_key_hdr and not auth_hdr.lower().startswith("bearer "):
                if raw_api_key and allow_api_key_scope:
                    key_row = auth_svc.verify_api_key(raw_api_key, required_scope=allow_api_key_scope)
                    if key_row:
                        g.current_user = {"id": key_row["created_by"], "username": f"apikey:{key_row['name']}", "role": "engineer"}
                        g.actor = f"apikey:{key_row['name']}"
                        g.auth_mode = "api_key"
                        return fn(*args, **kwargs)
                return jsonify({"ok": False, "error": "X-API-Key 无效、已吊销或无此接口权限"}), 401

            token = extract_bearer_token()
            if token:
                user = auth_svc.verify_session_token(token)
                if user:
                    if roles and user["role"] not in roles:
                        return jsonify({"ok": False, "error": f"权限不足：该操作需要角色 {list(roles)}"}), 403
                    g.current_user = user
                    g.actor = user["username"]
                    g.auth_mode = "session"
                    return fn(*args, **kwargs)

            return jsonify({"ok": False, "error": "未登录或凭证已失效，请先登录或提供有效的 X-API-Key"}), 401
        return wrapper
    return decorator
