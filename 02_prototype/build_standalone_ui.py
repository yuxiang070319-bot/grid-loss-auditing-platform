# -*- coding: utf-8 -*-
"""
Modular Frontend Bundler (02_prototype/build_standalone_ui.py)
将 frontend_src/{index.src.html, styles.css, engine3d.js, app.js} 与真实实测数据集
打包为：
  1. 02_prototype/app/templates/index.html（Flask V2 后端服务直接渲染）
  2. 02_prototype/app/standalone_preview.html（开发仓库离线直开版）
  3. D:\桌面\台区线损技术解决方案\台区线损审计平台_双击即开.html（若桌面镜像目录存在则同步输出）
"""

import json
import os
import shutil
from pathlib import Path

PROTO_DIR = Path(__file__).resolve().parent
SRC_ROOT = PROTO_DIR.parent
FE_DIR = PROTO_DIR / "frontend_src"
VENDOR_SRC = PROTO_DIR / "app" / "static" / "vendor"
DESK_ROOT = Path(r"D:\桌面\台区线损技术解决方案")


def build_embedded_payload() -> dict:
    with open(PROTO_DIR / "app" / "demo_dataset.json", "r", encoding="utf-8") as f:
        demo = json.load(f)
    with open(SRC_ROOT / "01_verification" / "verification_results.json", "r", encoding="utf-8") as f:
        verif = json.load(f)
    with open(SRC_ROOT / "01_verification" / "industry_benchmarks.json", "r", encoding="utf-8") as f:
        bench = json.load(f)

    # 同步内嵌 V2 AnalyticsEngine 同构的 3D 图表实测数据，确保双击离线版与在线版 100% 一致
    v1_cn = verif["V1_reporting_modes"]["china_holdout_delta2"]
    v1_op = verif["V1_reporting_modes"]["opsd_full_delta2"]
    v2 = verif["V2_telescoping_and_triage"]["telescoping_decay"]
    v4_cn = verif["V4_dynamic_confidence_band"]["china_15_areas"]["by_area"]
    trig_pro = v1_cn["prosumer"]["mode_a_60"]["trigger_rate_pct"]
    ws = ["1d", "2d", "3d", "7d", "15d", "30d"]

    charts_3d = {
        "bar3d": {
            "x_categories": ["原研究 E8", "Mode A-60", "Mode A-120", "Mode C-120/15", "Mode B-120"],
            "y_categories": ["中国普通用户", "中国光伏产消者", "德国 OPSD 完整表"],
            "z_unit": "%",
            "matrix": [
                [0, 0, 24.9], [1, 0, v1_cn["ordinary"]["mode_a_60"]["net_point_saving_pct"]],
                [2, 0, v1_cn["ordinary"]["mode_a_120"]["net_point_saving_pct"]],
                [3, 0, v1_cn["ordinary"]["mode_c_120_15"]["net_point_saving_pct"]],
                [4, 0, v1_cn["ordinary"]["mode_b_120"]["net_point_saving_incl_scalar_pct"]],
                [0, 1, 4.8], [1, 1, v1_cn["prosumer"]["mode_a_60"]["net_point_saving_pct"]],
                [2, 1, v1_cn["prosumer"]["mode_a_120"]["net_point_saving_pct"]],
                [3, 1, v1_cn["prosumer"]["mode_c_120_15"]["net_point_saving_pct"]],
                [4, 1, v1_cn["prosumer"]["mode_b_120"]["net_point_saving_incl_scalar_pct"]],
                [0, 2, 60.6], [1, 2, v1_op["mode_a_60"]["net_point_saving_pct"]],
                [2, 2, v1_op["mode_a_120"]["net_point_saving_pct"]],
                [3, 2, v1_op["mode_c_120_15"]["net_point_saving_pct"]],
                [4, 2, v1_op["mode_b_120"]["net_point_saving_incl_scalar_pct"]],
            ],
        },
        "pie3d": {
            "slices": [
                {"name": "粗档直接放行（误差 ≤ 2%）", "value": round(100.0 - trig_pro, 2), "color": "#10B981"},
                {"name": "精准边界触发 15min 补发", "value": round(trig_pro, 2), "color": "#F59E0B"},
                {"name": "白天云遮误触发（已归零）", "value": 0.0, "color": "#64748B"},
            ],
            "legacy_e8_slices": [
                {"name": "粗档直接放行", "value": 18.37, "color": "#10B981"},
                {"name": "全天盲触发回退（含云遮误回退）", "value": 81.63, "color": "#F43F5E"},
            ],
        },
        "surface3d": {
            "x_intervals_min": [30, 60, 120, 240],
            "y_groups": ["普通·平稳", "普通·一般", "普通·剧烈", "产消·平稳", "产消·一般", "产消·剧烈"],
            "z_unit": "%",
            "grid": [
                [0.641, 1.615, 3.382, 6.764],
                [1.160, 2.818, 5.276, 9.892],
                [1.842, 4.374, 7.873, 15.533],
                [0.615, 1.541, 3.153, 6.016],
                [0.384, 1.193, 2.676, 5.031],
                [2.266, 5.364, 9.684, 16.099],
            ],
        },
        "line_multi": {
            "x_labels": ["1 日", "2 日", "3 日", "7 日", "15 日", "30 日"],
            "series": [
                {"name": "60 min 中心窗", "values": [v2["60"][w]["p95_pct"] for w in ws]},
                {"name": "120 min 中心窗", "values": [v2["120"][w]["p95_pct"] for w in ws]},
                {"name": "240 min 中心窗", "values": [v2["240"][w]["p95_pct"] for w in ws]},
            ],
            "area_coverage": [
                {"area": k, "nhh": v["median_nhh"], "static_cov": v["static_loao_cov_pct"], "dynamic_cov": v["dyn_cold_cov_pct"]}
                for k, v in sorted(v4_cn.items())
            ],
        },
    }
    return {"demo": demo, "verification": verif, "benchmarks": bench, "charts3d": charts_3d}


def build():
    tpl = (FE_DIR / "index.src.html").read_text(encoding="utf-8")
    css = (FE_DIR / "styles.css").read_text(encoding="utf-8")
    engine3d = (FE_DIR / "engine3d.js").read_text(encoding="utf-8")
    app_js = (FE_DIR / "app.js").read_text(encoding="utf-8")
    data_json = json.dumps(build_embedded_payload(), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    html = (
        tpl.replace("/*__INJECT_CSS__*/", css)
        .replace("/*__INJECT_DATA__*/", data_json)
        .replace("/*__INJECT_ENGINE3D__*/", engine3d)
        .replace("/*__INJECT_APP__*/", app_js)
    )

    out_targets = [
        PROTO_DIR / "app" / "templates" / "index.html",
        PROTO_DIR / "app" / "standalone_preview.html",
        SRC_ROOT / "docs" / "index.html",
    ]
    if DESK_ROOT.exists():
        out_targets.append(DESK_ROOT / "台区线损审计平台_双击即开.html")

    for target in out_targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")
        print(f"[BUILD OK] {target} ({len(html.encode('utf-8')) / 1024:.1f} KB)")

    # 同步本地专业 ECharts + ECharts-GL 静态库到各交付/Pages 目录，确保在线与离线均毫秒级秒开 WebGL 3D
    if VENDOR_SRC.exists():
        vendor_targets = [
            PROTO_DIR / "app" / "vendor",
            SRC_ROOT / "docs" / "vendor",
        ]
        if DESK_ROOT.exists():
            vendor_targets.append(DESK_ROOT / "vendor")
        for vt in vendor_targets:
            vt.mkdir(parents=True, exist_ok=True)
            for js_file in VENDOR_SRC.glob("*.js"):
                shutil.copy2(js_file, vt / js_file.name)
            print(f"[VENDOR SYNC] {vt}")


if __name__ == "__main__":
    build()
