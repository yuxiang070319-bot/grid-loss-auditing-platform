# -*- coding: utf-8 -*-
"""线损审计仿真、3D 立体图表数据、运维日志与健康检查蓝图（backend/routes/audit_bp.py）"""

from flask import Blueprint, current_app, g, jsonify, request
from ..analytics import AnalyticsEngine
from ..auth import require_auth
from ..concurrency import ConcurrencyGuard
from ..db import Database, utc_now_iso

audit_bp = Blueprint("audit_bp", __name__, url_prefix="/api/v1/audit")


@audit_bp.route("/health", methods=["GET"])
def health():
    db: Database = current_app.extensions["db"]
    guard: ConcurrencyGuard = current_app.extensions["concurrency_guard"]
    with db.connect(readonly=True) as conn:
        u_cnt = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        d_cnt = conn.execute("SELECT COUNT(*) AS c FROM datasets").fetchone()["c"]
        l_cnt = conn.execute("SELECT COUNT(*) AS c FROM audit_logs").fetchone()["c"]
    metrics = guard.get_metrics()
    return jsonify({
        "ok": True,
        "service": "gridloss-platform",
        "version": "2.1.0",
        "timestamp": utc_now_iso(),
        "stats": {"users": u_cnt, "datasets": d_cnt, "audit_logs": l_cnt},
        "concurrency": {
            "inflight_total": metrics["inflight_total"],
            "inflight_heavy": metrics["inflight_heavy"],
            "max_heavy_inflight": metrics["max_heavy_inflight"],
            "rate_limit_enabled": metrics["rate_limit_enabled"],
        },
    })


@audit_bp.route("/concurrency", methods=["GET"])
def concurrency_status():
    """实时返回高并发限流、重计算背压槽位、有界线程池与 SQLite WAL 运行指标。"""
    guard: ConcurrencyGuard = current_app.extensions["concurrency_guard"]
    db: Database = current_app.extensions["db"]
    metrics = guard.get_metrics()
    max_heavy = max(1, int(metrics["max_heavy_inflight"]))
    heavy_ratio = metrics["inflight_heavy"] / max_heavy
    if heavy_ratio >= 1.0:
        load_status = "saturated"
    elif heavy_ratio >= 0.75:
        load_status = "busy"
    else:
        load_status = "healthy"
    return jsonify({
        "ok": True,
        "timestamp": utc_now_iso(),
        "status": load_status,
        **metrics,
        "metrics": metrics,
        "database": db.get_pragma_status(),
    })


@audit_bp.route("/overview", methods=["GET"])
def overview():
    eng: AnalyticsEngine = current_app.extensions["analytics"]
    return jsonify({"ok": True, **eng.get_overview()})


@audit_bp.route("/charts-3d", methods=["GET"])
def charts_3d():
    """提供 3D 立体柱状图 / 3D 立体饼图 / 3D 立体误差曲面图 / 多系列折线图标准数据。"""
    eng: AnalyticsEngine = current_app.extensions["analytics"]
    return jsonify({"ok": True, **eng.get_charts_3d_dataset()})


@audit_bp.route("/simulate/meter", methods=["POST"])
def sim_meter():
    body = request.get_json(silent=True) or {}
    eng: AnalyticsEngine = current_app.extensions["analytics"]
    data = eng.simulate_meter(
        meter_id=str(body.get("meter_id", "")),
        step_min=int(body.get("step_min", 60)),
        delta_pct=float(body.get("delta_pct", 2.0)),
    )
    return jsonify({"ok": True, **data})


@audit_bp.route("/simulate/symmetry", methods=["POST"])
def sim_symmetry():
    body = request.get_json(silent=True) or {}
    eng: AnalyticsEngine = current_app.extensions["analytics"]
    data = eng.simulate_symmetry_fault(
        area_code=str(body.get("area", "T003")),
        lam0_pct=float(body.get("lambda_pct", 5.0)),
        step_min=int(body.get("step_min", 60)),
        consumer_op=str(body.get("consumer_operator", "rect_left")),
        phase_shift_min=int(body.get("phase_shift_min", 0)),
    )
    return jsonify({"ok": True, **data})


@audit_bp.route("/simulate/triage", methods=["POST"])
def sim_triage():
    body = request.get_json(silent=True) or {}
    eng: AnalyticsEngine = current_app.extensions["analytics"]
    data = eng.simulate_triage(
        area_code=str(body.get("area", "T007")),
        scenario=str(body.get("scenario", "cross_day_shift")),
        magnitude_pct=float(body.get("magnitude_pct", 1.5)),
        lam0_pct=float(body.get("lambda_pct", 5.0)),
    )
    return jsonify({"ok": True, **data})


@audit_bp.route("/logs", methods=["GET"])
@require_auth(roles=("admin", "engineer", "viewer"), allow_api_key_scope="audit")
def list_logs():
    db: Database = current_app.extensions["db"]
    limit = int(request.args.get("limit", 60))
    action = request.args.get("action")
    return jsonify({"ok": True, "logs": db.query_logs(limit=limit, action=action)})
