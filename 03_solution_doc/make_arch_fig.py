# -*- coding: utf-8 -*-
"""绘制端—边—云总体技术架构图（高分辨率 PNG，用于解决方案书与专利/演示复用）。"""

import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

OUT_PNG = r"C:\Users\LENOVO\.gemini\antigravity\scratch\taqu-line-loss-solution\03_solution_doc\fig_arch_end_edge_cloud.png"


def add_box(ax, x, y, w, h, title, body, fc, ec, title_color="#0f294a", title_size=10, body_size=8.4):
    box = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.012,rounding_size=0.015",
                         facecolor=fc, edgecolor=ec, linewidth=1.6)
    ax.add_patch(box)
    ax.text(x + w / 2, y + h - 0.032, title, ha="center", va="top",
            fontsize=title_size, fontweight="bold", color=title_color)
    if body:
        ax.text(x + w / 2, y + h - 0.072, body, ha="center", va="top",
                fontsize=body_size, color="#1e293b", linespacing=1.35)


def main():
    fig, ax = plt.subplots(figsize=(13.2, 7.6), dpi=300)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    ax.text(0.5, 0.968, "低压台区线损双侧对称计量与边界感知自适应降频 —— 端—边—云协同技术架构",
            ha="center", va="center", fontsize=14, fontweight="bold", color="#0f294a")

    # 三层横带底框
    layers = [
        (0.03, 0.67, 0.94, 0.25, "#eff6ff", "#2563eb", "云侧：营配贯通同期线损精益审计主站"),
        (0.03, 0.31, 0.94, 0.30, "#ecfdf5", "#059669", "边侧：台区智能融合终端 TTU (ARM ≥1GHz / 1~2GB RAM / Docker 容器化边缘 APP)"),
        (0.03, 0.04, 0.94, 0.21, "#fff7ed", "#d97706", "端侧：存量公变考核总表 + 居民/分布式光伏产消者智能电能表（零硬件改造）"),
    ]
    for x, y, w, h, fc, ec, lbl in layers:
        band = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.008,rounding_size=0.015",
                              facecolor=fc, edgecolor=ec, linewidth=1.8, linestyle="-")
        ax.add_patch(band)
        ax.text(x + 0.016, y + h - 0.016, lbl, ha="left", va="top",
                fontsize=10.5, fontweight="bold", color=ec)

    # 云侧 3 个核心模块
    add_box(ax, 0.055, 0.695, 0.275, 0.175,
            "⑤ 台区画像动态误差置信带引擎",
            "按有效户数 N_eff / 基准 λ_0 / 光伏占比\n与当日边界特征独立实时定带\n(小台区 T007 覆盖 77%→100%)",
            "#ffffff", "#3b82f6")
    add_box(ax, 0.362, 0.695, 0.275, 0.175,
            "⑥ 真/假异常二级分流与派单中心",
            "一级：动态置信带脱敏统计扰动\n二级：3日 Telescoping 拦截跨日假异常\n(误报 99.9%→0.1%, 真异常检出 100%)",
            "#ffffff", "#3b82f6")
    add_box(ax, 0.670, 0.695, 0.275, 0.175,
            "⑦ 三源真值标定与下游协同溯源",
            "同步考核总表+户表+表码闭环标定\n真异常联动：等效电阻 / 户变拓扑\n/ 多源窃电检测 / 互感器校验",
            "#ffffff", "#3b82f6")

    # 边侧 4 个核心模块
    add_box(ax, 0.050, 0.335, 0.210, 0.220,
            "① 通道分级路由模块",
            "Level 0：日冻结表码直读\n  (零误差，全业务/贸易结算)\nLevel 1：表码中断/老旧通道\n  → 启用对称中心窗求积\n缺测自动全天 15min 兜底",
            "#ffffff", "#10b981")
    add_box(ax, 0.278, 0.335, 0.220, 0.220,
            "② 式(10b)边界感知编码器",
            "Mode A：日界精确残差闭环\n  (零改规约，产消净省 67~71%)\nMode B：零点+6B单标量配平\n  (净省 86.5%，浮点零误差)\nMode C：零滞后无缝变步长",
            "#ffffff", "#10b981")
    add_box(ax, 0.516, 0.335, 0.210, 0.220,
            "③ 四维对称契约网关",
            "强制供/售双侧四维一致：\n• 算子统一 trapz(禁左矩/Simp)\n• 网格同档(禁粗细拼接)\n• 窗口相位 0 偏移对齐\n• R95 锁定 98.0%+(防11.5%)",
            "#ffffff", "#10b981")
    add_box(ax, 0.744, 0.335, 0.205, 0.220,
            "④ 聚合级 Top-K 协同调度",
            "利用多户边界误差自抵消\n仅台区总误差超限时定向召测\nTop-K 户（回采仅 0.68% 户日）\n单户环形缓存 484 B\n200 户全流程耗时 10.05 ms",
            "#ffffff", "#10b981")

    # 端侧 3 个对象
    add_box(ax, 0.06, 0.062, 0.27, 0.135,
            "公变母线考核总表 (0.2S/0.5S)",
            "双向供电功率 P_s(t) 与日冻结表码\n含配变铁损 P_0 + 线路/铜损 k·P^2",
            "#ffffff", "#f59e0b")
    add_box(ax, 0.365, 0.062, 0.27, 0.135,
            "普通居民智能电能表 (1.0/2.0级)",
            "本地保留 15 min 功率记录与表码\n无需改造表计硬件与计量芯片",
            "#ffffff", "#f59e0b")
    add_box(ax, 0.67, 0.062, 0.27, 0.135,
            "户用分布式光伏产消者双向表",
            "受电 P+(t) 与反送 P-(t) 分路计量\n夜间零出力→反送中心窗误差恒为 0",
            "#ffffff", "#f59e0b")

    # 层间通信箭头与标签
    ax.annotate("", xy=(0.50, 0.31), xytext=(0.50, 0.25),
                arrowprops=dict(arrowstyle="<->", color="#b45309", lw=2.2))
    ax.text(0.515, 0.28, "本地免费高速通道：HPLC (2~12 MHz OFDM) + HRF 双模 / RS485，保留 15 min 本地抄读",
            ha="left", va="center", fontsize=8.8, fontweight="bold", color="#9a3412")

    ax.annotate("", xy=(0.50, 0.67), xytext=(0.50, 0.61),
                arrowprops=dict(arrowstyle="<->", color="#1d4ed8", lw=2.2))
    ax.text(0.515, 0.64, "广域收费/并发瓶颈通道：4G/5G/专网 (DL/T 698.45 A-XDR / MQTT)，流量压降 67%~87%",
            ha="left", va="center", fontsize=8.8, fontweight="bold", color="#1e3a8a")

    plt.tight_layout()
    plt.savefig(OUT_PNG, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print("Saved architecture diagram:", OUT_PNG)


if __name__ == "__main__":
    main()
