# -*- coding: utf-8 -*-
"""数据接入、安全文件上传、外部 Webhook 推送与数据集维护蓝图（backend/routes/ingest_bp.py）"""

import json
from flask import Blueprint, Response, current_app, g, jsonify, request
from ..auth import require_auth
from ..config import AppConfig
from ..db import Database
from ..ingestion import (
    _parse_rows_to_records,
    evaluate_ingested_records,
    generate_csv_template,
    parse_uploaded_bytes,
    save_dataset,
)

ingest_bp = Blueprint("ingest_bp", __name__, url_prefix="/api/v1/ingest")


@ingest_bp.route("/template", methods=["GET"])
def download_template():
    csv_text = generate_csv_template()
    return Response(
        csv_text.encode("utf-8-sig"),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=gridloss_upload_template_96pts.csv"},
    )


@ingest_bp.route("/upload", methods=["POST"])
@require_auth(roles=("admin", "engineer"), allow_api_key_scope="ingest")
def upload_file():
    cfg: AppConfig = current_app.extensions["app_config"]
    db: Database = current_app.extensions["db"]
    if "file" not in request.files:
        return jsonify({"ok": False, "error": "未检测到上传文件字段 'file'"}), 400
    f = request.files["file"]
    if not f or not f.filename:
        return jsonify({"ok": False, "error": "文件名为空"}), 400

    raw = f.read()
    max_bytes = cfg.MAX_UPLOAD_MB * 1024 * 1024
    if len(raw) > max_bytes:
        return jsonify({"ok": False, "error": f"文件大小超限（最大允许 {cfg.MAX_UPLOAD_MB} MB）"}), 413

    try:
        step_min = int(request.form.get("step_min", 60))
        delta_pct = float(request.form.get("delta_pct", 2.0))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "参数 step_min 或 delta_pct 格式非法"}), 400
    ds_name = (request.form.get("name") or f.filename).strip()

    try:
        ext, records = parse_uploaded_bytes(f.filename, raw, cfg.ALLOWED_EXTENSIONS)
        summary = evaluate_ingested_records(records, step_min=step_min, delta_pct=delta_pct)
        saved = save_dataset(db, ds_name, "file_upload", ext, records, summary, g.actor)
    except ValueError as e:
        db.log_audit(g.actor, "DATASET_UPLOAD_REJECT", target=f.filename, status="ERROR", detail={"reason": str(e)})
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": f"文件解析失败：{str(e)}"}), 400

    return jsonify({"ok": True, "dataset": saved}), 201


@ingest_bp.route("/webhook", methods=["POST"])
@require_auth(roles=("admin", "engineer"), allow_api_key_scope="ingest")
def webhook_push():
    """标准外部系统实时接入端点（供 TTU 边缘终端 / 用采前置机通过 X-API-Key 推送 JSON 断面）。"""
    db: Database = current_app.extensions["db"]
    body = request.get_json(silent=True)
    if not isinstance(body, (dict, list)) or not body:
        return jsonify({"ok": False, "error": "请求体须为标准 JSON 对象或数组"}), 400
    rows = body.get("records") if isinstance(body, dict) and "records" in body else (body if isinstance(body, list) else [body])
    try:
        step_min = int(body.get("step_min", 60)) if isinstance(body, dict) else 60
        delta_pct = float(body.get("delta_pct", 2.0)) if isinstance(body, dict) else 2.0
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "参数 step_min 或 delta_pct 格式非法"}), 400
    ds_name = str(body.get("name", "TTU外部实时推送批次")) if isinstance(body, dict) else "TTU外部实时推送批次"

    try:
        records = _parse_rows_to_records(rows)
        summary = evaluate_ingested_records(records, step_min=step_min, delta_pct=delta_pct)
        saved = save_dataset(db, ds_name, "webhook_push", ".json", records, summary, g.actor)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, "dataset": saved}), 201


@ingest_bp.route("/datasets", methods=["GET"])
@require_auth(roles=("admin", "engineer", "viewer"), allow_api_key_scope="audit")
def list_datasets():
    db: Database = current_app.extensions["db"]
    with db.connect(readonly=True) as conn:
        rows = conn.execute(
            "SELECT id, name, source_type, file_ext, area_id, record_count, uploaded_by, summary_json, created_at FROM datasets ORDER BY id DESC LIMIT 100"
        ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["summary"] = json.loads(item.pop("summary_json", "{}"))
        out.append(item)
    return jsonify({"ok": True, "datasets": out})


@ingest_bp.route("/datasets/<int:ds_id>", methods=["DELETE"])
@require_auth(roles=("admin", "engineer"))
def delete_dataset(ds_id: int):
    db: Database = current_app.extensions["db"]
    is_admin = g.current_user.get("role") == "admin"
    with db.connect() as conn:
        row = conn.execute("SELECT id, uploaded_by FROM datasets WHERE id = ?", (ds_id,)).fetchone()
        if not row:
            return jsonify({"ok": False, "error": "数据集不存在"}), 404
        if (not is_admin) and row["uploaded_by"] != g.actor:
            return jsonify({"ok": False, "error": "权限不足：仅数据集上传人或系统管理员可删除该批次"}), 403
        conn.execute("DELETE FROM datasets WHERE id = ?", (ds_id,))
    db.log_audit(g.actor, "DATASET_DELETE", target=str(ds_id))
    return jsonify({"ok": True, "deleted_id": ds_id})
