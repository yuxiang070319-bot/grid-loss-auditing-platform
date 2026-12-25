# -*- coding: utf-8 -*-
"""全协议外部大模型 API Key 配置、预设清单、安全探活与 AI 智能诊断分析蓝图（backend/routes/ai_bp.py）"""

from flask import Blueprint, current_app, g, jsonify, request
from ..ai_service import AIService, PROVIDER_PRESETS, SUPPORTED_PROTOCOLS
from ..auth import require_auth

ai_bp = Blueprint("ai_bp", __name__, url_prefix="/api/v1/ai")


def _json_dict() -> dict:
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


@ai_bp.route("/providers", methods=["GET"])
def list_providers():
    """暴露标准外部大模型厂商预设清单与受支持协议列表（绝不含任何 API Key）。"""
    svc: AIService = current_app.extensions["ai_service"]
    return jsonify({
        "ok": True,
        "protocols": list(SUPPORTED_PROTOCOLS),
        "providers": svc.list_providers(),
        "presets": {k: dict(v) for k, v in PROVIDER_PRESETS.items()},
    })


@ai_bp.route("/config", methods=["GET"])
@require_auth()
def get_config():
    svc: AIService = current_app.extensions["ai_service"]
    return jsonify({"ok": True, "config": svc.get_public_config()})


@ai_bp.route("/config", methods=["POST"])
@require_auth(roles=("admin", "engineer"))
def save_config():
    body = _json_dict()
    svc: AIService = current_app.extensions["ai_service"]
    provider = str(body.get("provider", "openai_compatible")).strip() or "openai_compatible"
    preset = PROVIDER_PRESETS.get(provider.lower())

    raw_base = body.get("base_url")
    if raw_base is None:
        base_url = str(preset["base_url"]) if (preset and preset.get("base_url")) else "https://api.deepseek.com/v1"
    else:
        base_url = str(raw_base)

    raw_model = body.get("model")
    if raw_model is None:
        model = str(preset["default_model"]) if (preset and preset.get("default_model")) else "deepseek-chat"
    else:
        model = str(raw_model)

    try:
        cfg = svc.update_config(
            provider=provider,
            base_url=base_url,
            model=model,
            api_key=body.get("api_key"),
            actor=g.actor,
            protocol=body.get("protocol"),
            auth_header=body.get("auth_header"),
            local_only_mode=body.get("local_only_mode"),
        )
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, "config": cfg})


@ai_bp.route("/config/key", methods=["DELETE"])
@require_auth(roles=("admin", "engineer"))
def clear_key():
    svc: AIService = current_app.extensions["ai_service"]
    return jsonify({"ok": True, "config": svc.clear_api_key(g.actor)})


@ai_bp.route("/test", methods=["POST"])
@require_auth(roles=("admin", "engineer"))
def test_connection():
    """安全连通性探活测试（绝不泄露 Key；未配 Key 时清晰提示当前为离线专家规则引擎模式）。"""
    body = _json_dict()
    svc: AIService = current_app.extensions["ai_service"]
    try:
        res = svc.test_connection(
            actor=g.actor,
            override_provider=body.get("provider"),
            override_protocol=body.get("protocol"),
            override_base=body.get("base_url"),
            override_model=body.get("model"),
            override_key=body.get("api_key"),
            override_auth_header=body.get("auth_header"),
        )
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, **res})


@ai_bp.route("/analyze", methods=["POST"])
def analyze():
    """支持已登录用户或演示会话调用；如传入临时 override 参数仅用于当次请求，不落盘。"""
    raw_body = request.get_json(silent=True)
    if raw_body is not None and not isinstance(raw_body, dict):
        return jsonify({"ok": False, "error": "请求体须为 JSON 对象"}), 400
    body = raw_body or {}
    ctx = body.get("context")
    if ctx is not None and not isinstance(ctx, dict):
        return jsonify({"ok": False, "error": "参数 context 须为 JSON 对象"}), 400
    svc: AIService = current_app.extensions["ai_service"]
    actor = getattr(g, "actor", "workspace_user")
    try:
        res = svc.analyze(
            context=ctx or {},
            question=str(body.get("question", "")),
            actor=actor,
            override_key=body.get("api_key"),
            override_base=body.get("base_url"),
            override_model=body.get("model"),
            override_protocol=body.get("protocol"),
            override_auth_header=body.get("auth_header"),
            override_provider=body.get("provider"),
        )
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, **res})
