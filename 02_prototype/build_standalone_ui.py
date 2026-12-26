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
import sys
from pathlib import Path

PROTO_DIR = Path(__file__).resolve().parent
SRC_ROOT = PROTO_DIR.parent
FE_DIR = PROTO_DIR / "frontend_src"
VENDOR_SRC = PROTO_DIR / "app" / "static" / "vendor"
DESK_ROOT = Path(r"D:\桌面\台区线损技术解决方案")

if str(PROTO_DIR) not in sys.path:
    sys.path.insert(0, str(PROTO_DIR))


def build_embedded_payload() -> dict:
    from backend.analytics import AnalyticsEngine

    eng = AnalyticsEngine(PROTO_DIR, SRC_ROOT)
    # 直接复用后端 AnalyticsEngine.get_charts_3d_dataset()，确保在线接口与离线/GitHub Pages 100% 单一数据源同构
    return {
        "demo": eng.demo,
        "verification": eng.verif,
        "benchmarks": eng.bench,
        "charts3d": eng.get_charts_3d_dataset(),
    }


def build():
    tpl = (FE_DIR / "index.src.html").read_text(encoding="utf-8")
    css = (FE_DIR / "styles.css").read_text(encoding="utf-8")
    engine3d = (FE_DIR / "engine3d.js").read_text(encoding="utf-8")
    app_js = (FE_DIR / "app.js").read_text(encoding="utf-8")
    data_json = json.dumps(build_embedded_payload(), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    html_standard = (
        tpl.replace("/*__INJECT_CSS__*/", css)
        .replace("/*__INJECT_DATA__*/", data_json)
        .replace("/*__INJECT_ENGINE3D__*/", engine3d)
        .replace("/*__INJECT_APP__*/", app_js)
    )
    # 02_prototype/app/standalone_preview.html 直接复用同级已被 Git 跟踪的 ./static/vendor/，确保克隆仓库或解压 ZIP 即开不缺库
    html_app_preview = html_standard.replace('src="./vendor/echarts', 'src="./static/vendor/echarts')

    out_targets = [
        (PROTO_DIR / "app" / "templates" / "index.html", html_standard),
        (PROTO_DIR / "app" / "standalone_preview.html", html_app_preview),
        (SRC_ROOT / "docs" / "index.html", html_standard),
    ]
    extra_dir_env = os.environ.get("GRIDLOSS_SYNC_DIR", "").strip()
    sync_dirs = [Path(extra_dir_env)] if extra_dir_env else ([DESK_ROOT] if DESK_ROOT.exists() else [])
    for sd in sync_dirs:
        if sd.exists():
            out_targets.append((sd / "台区线损审计平台_双击即开.html", html_standard))
            out_targets.append((sd / "02_prototype" / "app" / "templates" / "index.html", html_standard))
            out_targets.append((sd / "02_prototype" / "app" / "standalone_preview.html", html_app_preview))
            if (sd / "docs").exists():
                out_targets.append((sd / "docs" / "index.html", html_standard))

    for target, content in out_targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        print(f"[BUILD OK] {target} ({len(content.encode('utf-8')) / 1024:.1f} KB)")

    # 同步本地专业 ECharts + ECharts-GL 静态库到各交付/Pages 目录，确保在线与离线均毫秒级秒开 WebGL 3D
    if VENDOR_SRC.exists():
        vendor_targets = [
            SRC_ROOT / "docs" / "vendor",
        ]
        for sd in sync_dirs:
            if sd.exists():
                vendor_targets.append(sd / "vendor")
        for vt in vendor_targets:
            vt.mkdir(parents=True, exist_ok=True)
            for js_file in VENDOR_SRC.glob("*.js"):
                shutil.copy2(js_file, vt / js_file.name)
            print(f"[VENDOR SYNC] {vt}")


if __name__ == "__main__":
    build()
