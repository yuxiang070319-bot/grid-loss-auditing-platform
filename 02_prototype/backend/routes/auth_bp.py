# -*- coding: utf-8 -*-
"""认证、用户维护与外部接入 API Key 管理蓝图（backend/routes/auth_bp.py）"""

import re
import sqlite3
from flask import Blueprint, current_app, g, jsonify, request
from ..auth import AuthService, extract_bearer_token, require_auth
from ..db import Database

auth_bp = Blueprint("auth_bp", __name__, url_prefix="/api/v1/auth")
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


def _json_dict() -> dict:
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


@auth_bp.route("/register", methods=["POST"])
def register():
    """平台自助注册接口：默认分配普通只读权限（viewer），严禁客户端自行提权；需管理员二次认证后方可升级为 engineer/admin。"""
    body = _json_dict()
    raw_user = body.get("username")
    raw_pass = body.get("password")
    raw_dn = body.get("display_name")
    if not isinstance(raw_user, str) or not isinstance(raw_pass, str):
        return jsonify({"ok": False, "error": "用户名与密码必须为字符串"}), 400

    username = raw_user.strip()
    password = raw_pass
    display_name = raw_dn.strip() if isinstance(raw_dn, str) and raw_dn.strip() else username
    if not username or len(username) < 3 or len(username) > 32:
        return jsonify({"ok": False, "error": "用户名长度需为 3~32 位字符"}), 400
    if not _USERNAME_RE.fullmatch(username):
        return jsonify({"ok": False, "error": "用户名仅允许英文字母、数字及 _ - ."}), 400
    if len(password) < 6:
        return jsonify({"ok": False, "error": "密码长度不得少于 6 位"}), 400

    auth_svc: AuthService = current_app.extensions["auth_service"]
    try:
        # 防提权：忽略请求体中任何 role 字段，自助注册默认锁定为只读 viewer（与使用说明书严格一致）
        auth_svc.create_user(username, password, "viewer", display_name[:64], actor=f"self:{username}")
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except sqlite3.IntegrityError:
        return jsonify({"ok": False, "error": "该用户名已被注册，请更换用户名"}), 409

    res = auth_svc.authenticate_user(username, password)
    if not res:
        return jsonify({"ok": False, "error": "注册成功但自动登录失败，请手动登录"}), 500
    token, user_info = res
    resp = jsonify({"ok": True, "token": token, "user": user_info, "message": "注册成功并已自动登录"})
    resp.set_cookie("gridloss_token", token, httponly=True, samesite="Lax", secure=request.is_secure)
    return resp, 201


@auth_bp.route("/login", methods=["POST"])
def login():
    body = _json_dict()
    raw_user = body.get("username")
    raw_pass = body.get("password")
    username = raw_user.strip() if isinstance(raw_user, str) else ""
    password = raw_pass if isinstance(raw_pass, str) else ""
    auth_svc: AuthService = current_app.extensions["auth_service"]
    res = auth_svc.authenticate_user(username, password)
    if not res:
        db: Database = current_app.extensions["db"]
        db.log_audit(username or "anonymous", "AUTH_LOGIN", target="session", status="DENIED")
        return jsonify({"ok": False, "error": "用户名或密码错误"}), 401
    token, user_info = res
    resp = jsonify({"ok": True, "token": token, "user": user_info})
    resp.set_cookie("gridloss_token", token, httponly=True, samesite="Lax", secure=request.is_secure)
    return resp


@auth_bp.route("/logout", methods=["POST"])
def logout():
    auth_svc: AuthService = current_app.extensions["auth_service"]
    tok = extract_bearer_token()
    auth_svc.revoke_session_token(tok)
    resp = jsonify({"ok": True, "message": "已安全退出登录"})
    resp.delete_cookie("gridloss_token", httponly=True, samesite="Lax")
    return resp


@auth_bp.route("/me", methods=["GET"])
@require_auth()
def me():
    return jsonify({"ok": True, "user": g.current_user, "auth_mode": g.auth_mode})


@auth_bp.route("/change-password", methods=["POST"])
@require_auth()
def change_password():
    body = _json_dict()
    raw_old = body.get("old_password")
    raw_new = body.get("new_password")
    if not isinstance(raw_old, str) or not isinstance(raw_new, str):
        return jsonify({"ok": False, "error": "原密码与新密码必须为字符串"}), 400
    auth_svc: AuthService = current_app.extensions["auth_service"]
    try:
        ok = auth_svc.change_password(
            g.current_user["id"],
            g.current_user["username"],
            raw_old,
            raw_new,
            keep_token=extract_bearer_token(),
        )
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    if not ok:
        return jsonify({"ok": False, "error": "原密码不正确"}), 400
    return jsonify({"ok": True, "message": "密码修改成功"})


@auth_bp.route("/users", methods=["GET"])
@require_auth(roles=("admin",))
def list_users():
    db: Database = current_app.extensions["db"]
    with db.connect(readonly=True) as conn:
        rows = conn.execute(
            "SELECT id, username, role, display_name, is_active, created_at, last_login_at FROM users ORDER BY id ASC"
        ).fetchall()
    return jsonify({"ok": True, "users": [dict(r) for r in rows]})


@auth_bp.route("/users", methods=["POST"])
@require_auth(roles=("admin",))
def create_user():
    body = _json_dict()
    raw_user = body.get("username")
    raw_pass = body.get("password")
    raw_role = body.get("role", "engineer")
    raw_dn = body.get("display_name", "")
    if not isinstance(raw_user, str) or not isinstance(raw_pass, str) or not isinstance(raw_role, str):
        return jsonify({"ok": False, "error": "请求参数类型非法"}), 400
    username = raw_user.strip()
    if not _USERNAME_RE.fullmatch(username):
        return jsonify({"ok": False, "error": "用户名长度需为 3~32 位，且仅允许英文字母、数字及 _ - ."}), 400
    auth_svc: AuthService = current_app.extensions["auth_service"]
    try:
        u = auth_svc.create_user(
            username,
            raw_pass,
            raw_role.strip(),
            raw_dn.strip() if isinstance(raw_dn, str) else "",
            g.actor,
        )
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    except sqlite3.IntegrityError:
        return jsonify({"ok": False, "error": "用户名已存在"}), 409
    return jsonify({"ok": True, "user": u}), 201


def _verify_admin_reauth(db: Database, admin_user_id: int, raw_password: str) -> bool:
    from werkzeug.security import check_password_hash
    if not raw_password:
        return False
    with db.connect(readonly=True) as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ? AND is_active = 1", (admin_user_id,)).fetchone()
    return bool(row and check_password_hash(row["password_hash"], raw_password))


@auth_bp.route("/users/<int:user_id>/role", methods=["PATCH"])
@require_auth(roles=("admin",))
def update_user_role(user_id: int):
    """组织权限分配接口：仅管理员可给公司员工分配/变更角色（admin/engineer/viewer）或启停账号，强制要求管理员密码二次认证。"""
    body = _json_dict()
    new_role = body.get("role")
    is_active = body.get("is_active")
    if new_role is not None and new_role not in ("admin", "engineer", "viewer"):
        return jsonify({"ok": False, "error": "角色仅允许 admin / engineer / viewer"}), 400

    db: Database = current_app.extensions["db"]
    if not _verify_admin_reauth(db, g.current_user["id"], str(body.get("admin_password") or "")):
        db.log_audit(g.actor, "ADMIN_REAUTH_FAIL", target=f"user:{user_id}", status="DENIED")
        return jsonify({"ok": False, "error": "管理员二次身份认证失败：修改员工角色或状态必须提供正确的管理员密码"}), 403

    with db.connect() as conn:
        target = conn.execute("SELECT id, username, role, is_active FROM users WHERE id = ?", (user_id,)).fetchone()
        if not target:
            return jsonify({"ok": False, "error": "目标用户不存在"}), 404

        final_role = new_role if new_role is not None else target["role"]
        final_active = int(bool(is_active)) if is_active is not None else int(target["is_active"])

        if target["role"] == "admin" and (final_role != "admin" or final_active == 0):
            cnt = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'admin' AND is_active = 1").fetchone()["c"]
            if cnt <= 1:
                return jsonify({"ok": False, "error": "系统至少需保留一名有效管理员，禁止降权或停用最后一名管理员"}), 400

        conn.execute(
            "UPDATE users SET role = ?, is_active = ? WHERE id = ?",
            (final_role, final_active, user_id),
        )
        if final_active == 0:
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    db.log_audit(g.actor, "USER_ROLE_UPDATE", target=target["username"], detail={"role": final_role, "is_active": bool(final_active)})
    return jsonify({"ok": True, "user": {"id": user_id, "username": target["username"], "role": final_role, "is_active": bool(final_active)}})


@auth_bp.route("/users/<int:user_id>", methods=["DELETE"])
@require_auth(roles=("admin",))
def delete_user(user_id: int):
    """管理员删除员工账号接口：强制二次身份密码认证，禁止删除自己或最后一名管理员，同步清会话。"""
    body = _json_dict()
    db: Database = current_app.extensions["db"]
    if not _verify_admin_reauth(db, g.current_user["id"], str(body.get("admin_password") or "")):
        db.log_audit(g.actor, "ADMIN_REAUTH_FAIL", target=f"delete_user:{user_id}", status="DENIED")
        return jsonify({"ok": False, "error": "删除员工需要通过管理员二次身份认证：密码缺失或错误"}), 403

    if user_id == g.current_user["id"]:
        return jsonify({"ok": False, "error": "禁止删除当前正在登录的管理员本人账号"}), 400

    with db.connect() as conn:
        target = conn.execute("SELECT id, username, role FROM users WHERE id = ?", (user_id,)).fetchone()
        if not target:
            return jsonify({"ok": False, "error": "目标员工账号不存在"}), 404
        if target["role"] == "admin":
            cnt = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'admin' AND is_active = 1").fetchone()["c"]
            if cnt <= 1:
                return jsonify({"ok": False, "error": "系统至少需保留一名有效管理员，禁止删除最后一名管理员"}), 400
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM api_keys WHERE created_by = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.log_audit(g.actor, "USER_DELETE", target=target["username"], detail={"deleted_id": user_id, "prev_role": target["role"]})
    return jsonify({"ok": True, "deleted_id": user_id, "username": target["username"]})


@auth_bp.route("/api-keys", methods=["GET"])
@require_auth(roles=("admin", "engineer"))
def list_api_keys():
    db: Database = current_app.extensions["db"]
    is_admin = g.current_user.get("role") == "admin"
    with db.connect(readonly=True) as conn:
        if is_admin:
            rows = conn.execute(
                "SELECT id, name, key_prefix, scope, created_by, is_active, created_at, last_used_at FROM api_keys ORDER BY id DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, name, key_prefix, scope, created_by, is_active, created_at, last_used_at FROM api_keys WHERE created_by = ? ORDER BY id DESC",
                (g.current_user["id"],),
            ).fetchall()
    return jsonify({"ok": True, "api_keys": [dict(r) for r in rows]})


@auth_bp.route("/api-keys", methods=["POST"])
@require_auth(roles=("admin", "engineer"))
def create_api_key():
    body = _json_dict()
    raw_name = body.get("name", "TTU边缘终端接入凭证")
    raw_scope = body.get("scope", "ingest,audit")
    name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else "TTU边缘终端接入凭证"
    scope = raw_scope.strip() if isinstance(raw_scope, str) and raw_scope.strip() else "ingest,audit"
    auth_svc: AuthService = current_app.extensions["auth_service"]
    try:
        item = auth_svc.create_api_key(
            name=name[:64],
            scope=scope[:128],
            created_by_id=g.current_user["id"],
            actor=g.actor,
        )
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, "api_key_item": item}), 201


@auth_bp.route("/api-keys/<int:key_id>", methods=["DELETE"])
@require_auth(roles=("admin", "engineer"))
def revoke_api_key(key_id: int):
    auth_svc: AuthService = current_app.extensions["auth_service"]
    status = auth_svc.revoke_api_key(
        key_id,
        actor=g.actor,
        requester_id=g.current_user["id"],
        is_admin=(g.current_user.get("role") == "admin"),
    )
    if status == "not_found":
        return jsonify({"ok": False, "error": "未找到对应接入凭证"}), 404
    if status == "forbidden":
        return jsonify({"ok": False, "error": "权限不足：仅凭证创建人或系统管理员可吊销该 API Key"}), 403
    return jsonify({"ok": True, "revoked_id": key_id})
