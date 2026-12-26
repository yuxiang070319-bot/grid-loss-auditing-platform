# -*- coding: utf-8 -*-
"""
多格式安全文件上传、外部系统推送解析与批量 SDK 审计入库管道（backend/ingestion.py）
支持：
  - CSV / XLSX / JSON 负荷功率曲线上传（96点日序列或113点含跨日扩展序列）
  - 严格扩展名白名单、文件大小限制、路径穿越防护与空值完整性门控
  - 解析后立即调用边端 SDK 执行 Mode A / Mode B / Mode C 批量求积与省流审计并持久化入库
  - 提供标准 CSV 上传模板下载，方便一线供电所/实验数据直接对接
"""

import csv
import io
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Tuple
import numpy as np
import openpyxl

_POWER_COL_RE = re.compile(r"^[Pp]_\d+(?:_\d+)*$")

PROTO_DIR = Path(__file__).resolve().parent.parent
if str(PROTO_DIR / "sdk") not in sys.path:
    sys.path.insert(0, str(PROTO_DIR / "sdk"))

from boundary_meter_sdk import (
    DAY_LO,
    DAY_HI,
    DAY_STEPS,
    EXT_LEN,
    PAD_STEPS,
    BoundaryAdaptiveEncoder,
    MasterReconstructor,
    MeterDayRingBuffer,
    compute_boundary_scalars,
    reference_energy_15min,
)
from .db import Database, utc_now_iso


def _pad_96_or_97_to_113(arr: np.ndarray) -> np.ndarray:
    """
    若外部上传的是标准 96 点（00:00..23:45）或 97 点（00:00..24:00）日序列，
    自动用首尾端点常值延拓补齐至 113 点扩展缓冲（并标记 padded=True 供审计提示）。
    若已为 113 点完整跨日序列，则原样保留零延拓。
    """
    a = np.asarray(arr, dtype=np.float64)
    n = len(a)
    if n == EXT_LEN:
        return a.astype(np.float32)
    if n == DAY_STEPS:
        a = np.append(a, a[-1])  # 96 -> 97
        n = DAY_STEPS + 1
    if n == DAY_STEPS + 1:
        left = np.full(PAD_STEPS, a[0], dtype=np.float64)
        right = np.full(PAD_STEPS, a[-1], dtype=np.float64)
        return np.concatenate([left, a, right]).astype(np.float32)
    raise ValueError(f"单条功率序列点数必须为 96、97 或 113（15 min 步长），当前收到 {n} 点")


def _safe_float(val: Any, ctx_label: str) -> float:
    if val is None or (isinstance(val, str) and val.strip() == ""):
        raise ValueError(f"{ctx_label} 含非法空值或 NaN，按系统安全门控拒绝不安全插补")
    try:
        num = float(val)
    except (TypeError, ValueError):
        raise ValueError(f"{ctx_label} 含非数值内容 '{val}'，按系统安全门控拒绝导入")
    if not np.isfinite(num):
        raise ValueError(f"{ctx_label} 含非法空值或 NaN，按系统安全门控拒绝不安全插补")
    return num


def _parse_rows_to_records(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(rows, list):
        raise ValueError("数据记录必须为对象列表")
    records = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"第 {idx+1} 条记录必须为 JSON 对象")
        area_id = str(row.get("area_id") or row.get("area") or row.get("台区") or row.get("台区编号") or "CUSTOM_AREA").strip()
        meter_id = str(row.get("meter_id") or row.get("user_id") or row.get("user") or row.get("户号") or row.get("表号") or f"M{idx+1:04d}").strip()
        date_str = str(row.get("date") or row.get("日期") or utc_now_iso()[:10]).strip()
        user_type = str(row.get("user_type") or row.get("label") or row.get("用户类型") or "普通用户").strip()
        if user_type in ("1", "prosumer", "光伏产消者"):
            user_type = "光伏产消者"
        elif user_type in ("0", "ordinary", "普通用户", "普通居民用户"):
            user_type = "普通居民用户"

        ctx_lbl = f"记录 {meter_id} ({date_str})"
        if "p_net_ext" in row and isinstance(row["p_net_ext"], list):
            p_raw = np.array([_safe_float(x, ctx_lbl) for x in row["p_net_ext"]], dtype=np.float64)
        elif "power_series" in row and isinstance(row["power_series"], list):
            p_raw = np.array([_safe_float(x, ctx_lbl) for x in row["power_series"]], dtype=np.float64)
        else:
            # 严格识别 P_0..P_112 或 P_00_00..P_23_45 时序功率列，避免误匹配 p_factor / p_max 等元数据列
            p_cols = [k for k in row.keys() if isinstance(k, str) and _POWER_COL_RE.fullmatch(k.strip())]
            if not p_cols:
                raise ValueError(f"第 {idx+1} 行未找到功率序列列（需包含 P_0..P_95/P_112 或 p_net_ext 数组）")
            def sort_key(col_name: str):
                parts = col_name.strip().split("_")[1:]
                return tuple(int(p) for p in parts)
            p_cols.sort(key=sort_key)
            p_raw = np.array([_safe_float(row[k], ctx_lbl) for k in p_cols], dtype=np.float64)

        if not np.all(np.isfinite(p_raw)):
            raise ValueError(f"记录 {meter_id} ({date_str}) 含非法空值或 NaN，按系统安全门控拒绝不安全插补")

        ext_len_orig = len(p_raw)
        if ext_len_orig not in (DAY_STEPS, DAY_STEPS + 1, EXT_LEN):
            raise ValueError(f"单条功率序列点数必须为 96、97 或 113（15 min 步长），当前收到 {ext_len_orig} 点")

        reg_pos = row.get("register_kwh_pos")
        if reg_pos not in (None, "", "null"):
            reg_pos = _safe_float(reg_pos, f"{ctx_lbl} 正向寄存器表码")
            if reg_pos < 0.0:
                raise ValueError(f"{ctx_lbl} 正向寄存器表码不能为负数")
        else:
            reg_pos = None

        reg_neg = row.get("register_kwh_neg")
        if reg_neg not in (None, "", "null"):
            reg_neg = _safe_float(reg_neg, f"{ctx_lbl} 反向寄存器表码")
            if reg_neg < 0.0:
                raise ValueError(f"{ctx_lbl} 反向寄存器表码不能为负数")
        else:
            reg_neg = None

        records.append({
            "area_id": area_id,
            "meter_id": meter_id,
            "date": date_str,
            "user_type": user_type,
            "orig_points": ext_len_orig,
            "_raw_series": p_raw,
            "register_kwh_pos": reg_pos,
            "register_kwh_neg": reg_neg,
        })
    if not records:
        raise ValueError("上传数据为空，未解析到任何有效表计记录")

    # 多日连续 96/97 点曲线智能跨日拼接：若同批次存在同一 meter_id 相邻日期，优先使用真实前一日末尾 2h 与次日开头 2h 采样点
    day_lookup: Dict[Tuple[str, str], np.ndarray] = {}
    for rec in records:
        if rec["orig_points"] in (DAY_STEPS, DAY_STEPS + 1):
            day_lookup[(rec["meter_id"], rec["date"])] = rec["_raw_series"]

    for rec in records:
        p_raw = rec.pop("_raw_series")
        n_orig = rec["orig_points"]
        if n_orig == EXT_LEN:
            p_ext = p_raw.astype(np.float32)
            rec["padded_boundary"] = False
        else:
            prev_arr, next_arr = None, None
            try:
                dt_cur = datetime.strptime(rec["date"][:10], "%Y-%m-%d")
                prev_key = (rec["meter_id"], (dt_cur - timedelta(days=1)).strftime("%Y-%m-%d"))
                next_key = (rec["meter_id"], (dt_cur + timedelta(days=1)).strftime("%Y-%m-%d"))
                prev_arr = day_lookup.get(prev_key)
                next_arr = day_lookup.get(next_key)
            except ValueError:
                pass

            if prev_arr is not None and len(prev_arr) >= DAY_STEPS:
                left = prev_arr[DAY_STEPS - PAD_STEPS : DAY_STEPS]
            else:
                left = np.full(PAD_STEPS, p_raw[0], dtype=np.float64)

            if n_orig == DAY_STEPS + 1:
                day_97 = p_raw
                right = next_arr[1 : PAD_STEPS + 1] if (next_arr is not None and len(next_arr) > PAD_STEPS) else np.full(PAD_STEPS, p_raw[-1], dtype=np.float64)
            else:
                if next_arr is not None and len(next_arr) > PAD_STEPS:
                    day_97 = np.append(p_raw, next_arr[0])
                    right = next_arr[1 : PAD_STEPS + 1]
                else:
                    day_97 = np.append(p_raw, p_raw[-1])
                    right = np.full(PAD_STEPS, p_raw[-1], dtype=np.float64)

            p_ext = np.concatenate([left, day_97, right]).astype(np.float32)
            rec["padded_boundary"] = bool(prev_arr is None or next_arr is None)

        rec["p_net_ext"] = [round(float(v), 4) for v in p_ext]
    return records


def _decode_text_auto(raw_bytes: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _parse_delimited_text(text: str) -> List[Dict[str, Any]]:
    sample = "\n".join(text.splitlines()[:5])
    delimiter = ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;| ")
        delimiter = dialect.delimiter
    except Exception:
        for cand in ("\t", ";", "|", ","):
            if cand in sample:
                delimiter = cand
                break
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    return [r for r in reader if any(v and str(v).strip() for v in r.values())]


def parse_uploaded_bytes(filename: str, raw_bytes: bytes, allowed_exts: set) -> Tuple[str, List[Dict[str, Any]]]:
    safe_name = os.path.basename(filename or "")
    ext = Path(safe_name).suffix.lower()
    if ext not in allowed_exts:
        raise ValueError(f"不支持的文件格式 '{ext}'，仅允许 {sorted(allowed_exts)}")

    if ext == ".json":
        obj = json.loads(_decode_text_auto(raw_bytes))
        if isinstance(obj, dict):
            rows = obj.get("records") or obj.get("data") or obj.get("items") or [obj]
        elif isinstance(obj, list):
            rows = obj
        else:
            raise ValueError("JSON 结构无法识别，请提供对象或记录数组")
        return ext, _parse_rows_to_records(rows)

    if ext in (".jsonl", ".ndjson"):
        text = _decode_text_auto(raw_bytes)
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        return ext, _parse_rows_to_records(rows)

    if ext in (".csv", ".tsv", ".txt"):
        rows = _parse_delimited_text(_decode_text_auto(raw_bytes))
        return ext, _parse_rows_to_records(rows)

    if ext == ".xlsx":
        # 预检 XLSX 内部 XML 解压总大小与条目数，防御高压缩比 XML 内存耗尽攻击
        max_xlsx_uncompressed = 50 * 1024 * 1024
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zchk:
                infos = zchk.infolist()
                if len(infos) > 250:
                    raise ValueError("Excel (.xlsx) 内部组件数异常超限，已拒绝解析")
                total_sz = 0
                for inf in infos:
                    if inf.is_dir():
                        continue
                    total_sz += inf.file_size
                    if total_sz > max_xlsx_uncompressed:
                        raise ValueError("Excel (.xlsx) 解压后体积超过 50 MB 安全上限")
        except zipfile.BadZipFile:
            raise ValueError("无效或已损坏的 .xlsx 文件（非标准 OpenXML 格式）") from None

        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        try:
            ws = wb.active
            it = ws.iter_rows(values_only=True)
            first_row = next(it, None)
            if first_row is None:
                raise ValueError("Excel 工作表为空，未检测到表头")
            header = [str(c).strip() if c is not None else "" for c in first_row]
            rows = []
            for vals in it:
                if not any(v is not None for v in vals):
                    continue
                rows.append({header[i]: vals[i] for i in range(min(len(header), len(vals))) if header[i]})
        finally:
            wb.close()
        return ext, _parse_rows_to_records(rows)

    if ext == ".xls":
        # 兼容部分电力营销/采集系统导出的文本型（TSV/CSV）或 SpreadsheetML XML 2003 型 .xls
        if not raw_bytes.startswith(b"\xd0\xcf\x11\xe0"):
            text = _decode_text_auto(raw_bytes)
            low = text.lower()
            if "<workbook" in low and "<row" in low and "<!doctype" not in low and "<!entity" not in low:
                try:
                    root = ET.fromstring(text)
                    xml_rows = []
                    for r_el in root.iter():
                        if r_el.tag.split("}")[-1].lower() == "row":
                            cells = [
                                "".join(c_el.itertext()).strip()
                                for c_el in r_el
                                if c_el.tag.split("}")[-1].lower() == "cell"
                            ]
                            if any(cells):
                                xml_rows.append(cells)
                    if len(xml_rows) >= 2:
                        hdr = xml_rows[0]
                        dict_rows = [{hdr[i]: vals[i] for i in range(min(len(hdr), len(vals))) if hdr[i]} for vals in xml_rows[1:]]
                        return ext, _parse_rows_to_records(dict_rows)
                except Exception:
                    pass
            if "p_0" in low or "p_net_ext" in low:
                rows = _parse_delimited_text(text)
                if rows:
                    return ext, _parse_rows_to_records(rows)
        raise ValueError("检测到旧版二进制 BIFF .xls 文件；为保障零重依赖安全解析，请在 Excel/WPS 中另存为 .xlsx 或 .csv 后导入")

    if ext == ".xml":
        text = _decode_text_auto(raw_bytes)
        if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
            raise ValueError("出于本地安全防护，拒绝含外部实体声明的 XML 文件")
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise ValueError(f"XML 语法解析失败：{exc}") from None
        rows = []
        nodes = root.findall(".//record") or root.findall(".//meter") or root.findall(".//row") or list(root)
        for node in nodes:
            row: Dict[str, Any] = dict(node.attrib)
            for child in node:
                tag = child.tag.split("}")[-1]
                val = (child.text or "").strip()
                if tag in ("p_net_ext", "power_series") and ("," in val or "[" in val):
                    try:
                        row[tag] = json.loads(val) if val.startswith("[") else [float(x) for x in val.split(",") if x.strip()]
                    except (ValueError, json.JSONDecodeError) as exc:
                        raise ValueError(f"XML 节点 {tag} 数值格式非法：{exc}") from None
                else:
                    row[tag] = val
            if row:
                rows.append(row)
        return ext, _parse_rows_to_records(rows)

    if ext == ".zip":
        inner_allowed = allowed_exts - {".zip"}
        merged: List[Dict[str, Any]] = []
        max_uncompressed = 50 * 1024 * 1024
        max_entries = 200
        total_uncompressed = 0
        file_count = 0
        with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                norm = info.filename.replace("\\", "/")
                if norm.startswith("/") or ".." in norm.split("/") or "__MACOSX" in norm:
                    continue
                if Path(norm).suffix.lower() not in inner_allowed:
                    continue
                file_count += 1
                if file_count > max_entries:
                    raise ValueError(f"压缩包内文件数超限（最大允许 {max_entries} 个）")
                remaining = max_uncompressed - total_uncompressed
                if remaining <= 0 or info.file_size > remaining:
                    raise ValueError("压缩包解压总量超限（最大允许 50 MB）")
                # 按实际解压流限量读取，防止恶意伪造 ZIP file_size 头实施压缩炸弹攻击
                with zf.open(info, "r") as member:
                    sub_bytes = member.read(remaining + 1)
                if len(sub_bytes) > remaining:
                    raise ValueError("压缩包实际解压总量超限（最大允许 50 MB）")
                total_uncompressed += len(sub_bytes)
                _, sub_recs = parse_uploaded_bytes(os.path.basename(norm), sub_bytes, inner_allowed)
                merged.extend(sub_recs)
        if not merged:
            raise ValueError("ZIP 压缩包内未找到受支持的台区数据文件")
        return ext, merged

    raise ValueError(f"未实现解析器: {ext}")


def evaluate_ingested_records(records: List[Dict[str, Any]], step_min: int = 60, delta_pct: float = 2.0) -> Dict[str, Any]:
    """对上传或外部推送的整批表计数据自动执行 SDK 批量求积与降频审计汇总。"""
    if not records:
        raise ValueError("待评估记录列表为空")
    if step_min not in (15, 30, 60, 120, 240):
        raise ValueError("评估步长 step_min 仅支持 15 / 30 / 60 / 120 / 240 分钟")
    if not np.isfinite(delta_pct) or delta_pct <= 0.0 or delta_pct > 100.0:
        raise ValueError("误差门限 delta_pct 须位于 (0, 100] 区间内")
    enc = BoundaryAdaptiveEncoder()
    rec_eng = MasterReconstructor()

    n = len(records)
    padded_cnt = sum(1 for r in records if r.get("padded_boundary"))
    total_ref_pos = 0.0
    total_ref_neg = 0.0
    a_triggers = 0
    a_pts_sum = 0
    b_pts_sum = 0
    c_pts_sum = 0
    a_errs, b_errs, coarse_errs = [], [], []
    per_meter = []

    for r in records:
        p_ext = np.array(r["p_net_ext"], dtype=np.float32)
        buf = MeterDayRingBuffer(
            r["meter_id"],
            r["date"],
            p_ext,
            register_kwh_pos=r.get("register_kwh_pos"),
            register_kwh_neg=r.get("register_kwh_neg"),
        )
        p_pos, p_neg = buf.split_channels()
        e_pos = reference_energy_15min(p_pos)
        e_neg = reference_energy_15min(p_neg)
        total_ref_pos += e_pos
        total_ref_neg += e_neg

        pkt_a = enc.encode(buf, mode="MODE_A", step_min=step_min, delta_pct=delta_pct, prefer_register=False)
        pkt_b = enc.encode(buf, mode="MODE_B", step_min=step_min, prefer_register=False)
        pkt_c = enc.encode(buf, mode="MODE_C", step_min=max(step_min, 60), prefer_register=False)

        ea, _ = rec_eng.reconstruct(pkt_a)
        eb, _ = rec_eng.reconstruct(pkt_b)
        denom = max(e_pos, 1e-9)
        err_a = abs(ea - e_pos) / denom * 100.0 if e_pos >= 1e-6 else 0.0
        err_b = abs(eb - e_pos) / denom * 100.0 if e_pos >= 1e-6 else 0.0

        a_triggers += int(pkt_a.triggered_backfill)
        a_pts_sum += pkt_a.points_transmitted
        b_pts_sum += pkt_b.points_transmitted
        c_pts_sum += pkt_c.points_transmitted
        a_errs.append(err_a)
        b_errs.append(err_b)
        coarse_errs.append(pkt_a.predicted_rel_err_pct)

        per_meter.append({
            "area_id": r["area_id"],
            "meter_id": r["meter_id"],
            "date": r["date"],
            "user_type": r["user_type"],
            "eref_pos_kwh": round(e_pos, 4),
            "eref_neg_kwh": round(e_neg, 4),
            "coarse_err_pct": round(pkt_a.predicted_rel_err_pct, 4),
            "mode_a_triggered": pkt_a.triggered_backfill,
            "mode_a_err_pct": round(err_a, 4),
            "mode_b_err_pct": float(f"{err_b:.2e}"),
        })

    base_pts = n * DAY_STEPS
    total_ref_pos_r = round(total_ref_pos, 3)
    mode_a_save_r = round((1.0 - a_pts_sum / max(base_pts, 1)) * 100.0, 2)
    return {
        "record_count": n,
        "padded_boundary_count": padded_cnt,
        "boundary_note": (
            f"其中 {padded_cnt}/{n} 条单日孤立 96 点记录无相邻日上下文，跨日半窗已按首尾端点延拓估算；连续多日上传可自动拼接真实零点边界。"
            if padded_cnt > 0
            else "全部记录具备完整 113 点跨日真实采样窗口。"
        ),
        "step_min": step_min,
        "delta_pct": delta_pct,
        "total_ref_pos_kwh": total_ref_pos_r,
        "total_ref_kwh": total_ref_pos_r,
        "total_ref_neg_kwh": round(total_ref_neg, 3),
        "coarse_p95_err_pct": round(float(np.percentile(coarse_errs, 95)), 4),
        "mode_a_trigger_rate_pct": round(a_triggers / max(n, 1) * 100.0, 2),
        "mode_a_point_saving_pct": mode_a_save_r,
        "mode_a_net_saving_pct": mode_a_save_r,
        "mode_a_max_err_pct": round(float(max(a_errs)), 4),
        "mode_b_point_saving_pct": round((1.0 - (b_pts_sum + n) / max(base_pts, 1)) * 100.0, 2),
        "mode_b_max_err_pct": float(f"{max(b_errs):.2e}"),
        "mode_c_point_saving_pct": round((1.0 - c_pts_sum / max(base_pts, 1)) * 100.0, 2),
        "per_meter_preview": per_meter[:50],
    }


def save_dataset(
    db: Database,
    name: str,
    source_type: str,
    file_ext: str,
    records: List[Dict[str, Any]],
    summary: Dict[str, Any],
    actor: str,
) -> Dict[str, Any]:
    area_id = records[0]["area_id"] if records else "CUSTOM"
    now_s = utc_now_iso()
    with db.connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO datasets (name, source_type, file_ext, area_id, record_count, uploaded_by, summary_json, records_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                source_type,
                file_ext,
                area_id,
                len(records),
                actor,
                json.dumps(summary, ensure_ascii=False),
                json.dumps(records, ensure_ascii=False),
                now_s,
            ),
        )
        ds_id = cur.lastrowid
    db.log_audit(actor, "DATASET_INGEST", target=name, detail={"dataset_id": ds_id, "source_type": source_type, "records": len(records)})
    return {
        "id": ds_id,
        "name": name,
        "source_type": source_type,
        "file_ext": file_ext,
        "area_id": area_id,
        "record_count": len(records),
        "uploaded_by": actor,
        "created_at": now_s,
        "summary": summary,
    }


def generate_csv_template() -> str:
    """生成可供用户直接填写上传的标准 96 点（15 min）CSV 样例模板。"""
    buf = io.StringIO()
    cols = ["area_id", "meter_id", "date", "user_type"] + [f"P_{i}" for i in range(DAY_STEPS)]
    writer = csv.writer(buf)
    writer.writerow(cols)
    t = np.arange(DAY_STEPS) * 0.25
    # 示例 1：普通居民早晚高峰负荷
    p1 = np.clip(0.6 + 1.4 * np.exp(-0.5 * ((t - 8.0) / 1.5) ** 2) + 2.2 * np.exp(-0.5 * ((t - 19.5) / 2.0) ** 2), 0.1, None)
    writer.writerow(["T099", "T099_U001", "2026-12-25", "普通居民用户"] + [f"{v:.3f}" for v in p1])
    # 示例 2：午间光伏反送产消者（负值为向电网反送）
    p2 = 0.8 + 1.5 * np.exp(-0.5 * ((t - 20.0) / 1.8) ** 2) - 4.2 * np.exp(-0.5 * ((t - 12.5) / 2.2) ** 2)
    writer.writerow(["T099", "T099_U002", "2026-12-25", "光伏产消者"] + [f"{v:.3f}" for v in p2])
    return buf.getvalue()
