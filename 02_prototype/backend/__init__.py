# -*- coding: utf-8 -*-
"""
Flask 应用工厂（backend/__init__.py）
统一装配配置、SQLite 数据库、认证/RBAC、文件上传接入、AI 诊断分析、3D 图表数据引擎与向后兼容路由。
"""

from pathlib import Path
from flask import Flask, jsonify, render_template, request, send_from_directory

from .ai_service import AIService
from .analytics import AnalyticsEngine
from .auth import AuthService
from .concurrency import ConcurrencyGuard
from .config import AppConfig
from .db import Database
from .routes.ai_bp import ai_bp
from .routes.audit_bp import audit_bp
from .routes.auth_bp import auth_bp
from .routes.ingest_bp import ingest_bp


def create_app(
    runtime_dir: Path | None = None,
    concurrency_guard: ConcurrencyGuard | None = None,
) -> Flask:
    cfg = AppConfig(runtime_dir=runtime_dir)
    app = Flask(
        __name__,
        template_folder=str(cfg.PROTO_DIR / "app" / "templates"),
        static_folder=str(cfg.PROTO_DIR / "app" / "static"),
    )
    app.config["SECRET_KEY"] = cfg.SECRET_KEY
    app.config["MAX_CONTENT_LENGTH"] = cfg.MAX_UPLOAD_MB * 1024 * 1024

    db = Database(cfg.DB_PATH)
    db.init_schema(cfg.BOOTSTRAP_ADMIN_USER, cfg.BOOTSTRAP_ADMIN_PASS)
    guard = concurrency_guard if concurrency_guard is not None else ConcurrencyGuard.from_env()

    app.extensions["app_config"] = cfg
    app.extensions["db"] = db
    app.extensions["concurrency_guard"] = guard
    app.extensions["auth_service"] = AuthService(db, cfg.SESSION_TTL_HOURS)
    app.extensions["ai_service"] = AIService(db)
    app.extensions["analytics"] = AnalyticsEngine(cfg.PROTO_DIR, cfg.ROOT_DIR)

    # 注册标准化 v1 蓝图
    app.register_blueprint(auth_bp)
    app.register_blueprint(ingest_bp)
    app.register_blueprint(audit_bp)
    app.register_blueprint(ai_bp)

    @app.before_request
    def _concurrency_before():
        return app.extensions["concurrency_guard"].before_request()

    @app.after_request
    def _security_headers(resp):
        app.extensions["concurrency_guard"].apply_response_headers(resp)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        return resp

    @app.teardown_request
    def _concurrency_teardown(exc):
        app.extensions["concurrency_guard"].teardown_request(exc)

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/vendor/<path:filename>")
    def serve_vendor(filename: str):
        return send_from_directory(str(cfg.PROTO_DIR / "app" / "static" / "vendor"), filename)

    # === 向后兼容原 /api/* 路径（零破坏升级） ===
    def _legacy_json_dict() -> dict:
        body = request.get_json(silent=True)
        return body if isinstance(body, dict) else {}

    @app.route("/api/overview", methods=["GET"])
    def legacy_overview():
        return jsonify(app.extensions["analytics"].get_overview())

    @app.route("/api/simulate_meter", methods=["POST"])
    def legacy_sim_meter():
        body = _legacy_json_dict()
        try:
            return jsonify(app.extensions["analytics"].simulate_meter(
                meter_id=str(body.get("meter_id", "")),
                step_min=int(body.get("step_min", 60)),
                delta_pct=float(body.get("delta_pct", 2.0)),
            ))
        except (TypeError, ValueError) as e:
            return jsonify({"ok": False, "error": f"仿真参数非法：{e}"}), 400

    @app.route("/api/simulate_symmetry_fault", methods=["POST"])
    def legacy_sim_sym():
        body = _legacy_json_dict()
        try:
            return jsonify(app.extensions["analytics"].simulate_symmetry_fault(
                area_code=str(body.get("area", "T003")),
                lam0_pct=float(body.get("lambda_pct", 5.0)),
                step_min=int(body.get("step_min", 60)),
                consumer_op=str(body.get("consumer_operator", "rect_left")),
                phase_shift_min=int(body.get("phase_shift_min", 0)),
            ))
        except (TypeError, ValueError) as e:
            return jsonify({"ok": False, "error": f"仿真参数非法：{e}"}), 400

    @app.route("/api/simulate_triage", methods=["POST"])
    def legacy_sim_triage():
        body = _legacy_json_dict()
        try:
            return jsonify(app.extensions["analytics"].simulate_triage(
                area_code=str(body.get("area", "T007")),
                scenario=str(body.get("scenario", "cross_day_shift")),
                magnitude_pct=float(body.get("magnitude_pct", 1.5)),
                lam0_pct=float(body.get("lambda_pct", 5.0)),
            ))
        except (TypeError, ValueError) as e:
            return jsonify({"ok": False, "error": f"仿真参数非法：{e}"}), 400

    @app.errorhandler(413)
    def handle_413(_):
        return jsonify({"ok": False, "error": f"上传文件体积超过 {cfg.MAX_UPLOAD_MB} MB 限制"}), 413

    return app
