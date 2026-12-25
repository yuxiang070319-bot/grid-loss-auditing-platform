# -*- coding: utf-8 -*-
"""绘制符合专利附图清晰度要求的系统框图 (图1，零穿线正交布线) 与方法流程图 (图2)。"""

import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

FIG_DIR = r"C:\Users\LENOVO\.gemini\antigravity\scratch\taqu-line-loss-solution\04_ip_package\figures"
os.makedirs(FIG_DIR, exist_ok=True)


def draw_box(ax, x, y, w, h, text, fc="#ffffff", ec="#111827", lw=1.4, fs=9.0, bold=False, pad=0.006):
    b = FancyBboxPatch((x + pad, y + pad), w - 2 * pad, h - 2 * pad,
                       boxstyle=f"round,pad={pad},rounding_size=0.012",
                       facecolor=fc, edgecolor=ec, linewidth=lw, zorder=3)
    ax.add_patch(b)
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
            fontsize=fs, fontweight="bold" if bold else "normal", color="#111827", linespacing=1.32, zorder=4)


def make_system_fig():
    fig, ax = plt.subplots(figsize=(11.8, 6.8), dpi=300)
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")

    ax.text(0.5, 0.968, "图 1  低压台区线损边界感知自适应降频及对称计量系统框图",
            ha="center", va="center", fontsize=12.5, fontweight="bold")

    # 三层分组框
    for x, y, w, h, lbl in [
        (0.03, 0.03, 0.94, 0.185, "端侧采集层（100）"),
        (0.03, 0.275, 0.94, 0.365, "边侧融合治理层（200）"),
        (0.03, 0.70, 0.94, 0.225, "云侧精益审计层（300）"),
    ]:
        g = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.005,rounding_size=0.012",
                           facecolor="#f9fafb", edgecolor="#374151", linewidth=1.2, linestyle="--", zorder=1)
        ax.add_patch(g)
        ax.text(x + 0.015, y + h - 0.014, lbl, ha="left", va="top", fontsize=9.8, fontweight="bold", color="#1f2937", zorder=2)

    # 端侧模块 (101, 102, 103)
    draw_box(ax, 0.06, 0.055, 0.265, 0.115, "公变母线考核总表（101）\n供电功率断面与日冻结表码")
    draw_box(ax, 0.367, 0.055, 0.265, 0.115, "常规负荷智能电表（102）\n本地 15 min 功率记录与表码")
    draw_box(ax, 0.675, 0.055, 0.265, 0.115, "分布式光伏双向电表（103）\n受电与反送功率分路记录")

    # 边侧下排模块 (201, 202, 203, 204) —— 下接端侧
    draw_box(ax, 0.055, 0.305, 0.195, 0.135, "跨日环形缓存模块\n（201）", bold=True)
    draw_box(ax, 0.285, 0.305, 0.195, 0.135, "通道分级路由模块\n（202）", bold=True)
    draw_box(ax, 0.515, 0.305, 0.205, 0.135, "边界感知降频编码模块\n（203：Mode A/B/C）", bold=True)
    draw_box(ax, 0.755, 0.305, 0.190, 0.135, "聚合级协同补点模块\n（204：Top-K 调度）", bold=True)

    # 边侧上排汇聚模块 (205) —— 上接云侧，彻底零交叉
    draw_box(ax, 0.285, 0.490, 0.435, 0.105, "四维对称契约校验网关（205）\n算子对称 · 网格对称 · 零相位对齐 · 边界完整", bold=True)

    # 云侧模块 (301, 302, 303)
    draw_box(ax, 0.06, 0.725, 0.265, 0.145, "无偏置电量重建模块（301）\n统一梯形求积与零点标量配平", bold=True)
    draw_box(ax, 0.367, 0.725, 0.265, 0.145, "动态误差置信带模块（302）\n户数缩放与实时边界误差定带", bold=True)
    draw_box(ax, 0.675, 0.725, 0.265, 0.145, "跨日二级异常分流模块（303）\n多日抵消脱敏与真异常派单", bold=True)

    line_kw = dict(color="#111827", lw=1.35, zorder=2)
    arr_kw = dict(arrowstyle="-|>", color="#111827", lw=1.35, mutation_scale=12, zorder=2)

    # 端侧正交总线汇聚至 201
    bus_y = 0.245
    for cx in (0.1925, 0.50, 0.8075):
        ax.plot([cx, cx], [0.170, bus_y], **line_kw)
    ax.plot([0.1525, 0.8075], [bus_y, bus_y], **line_kw)
    ax.annotate("", xy=(0.1525, 0.305), xytext=(0.1525, bus_y), arrowprops=arr_kw)

    # 201 -> 202 -> 203 -> 204
    for x1, x2 in [(0.250, 0.285), (0.480, 0.515), (0.720, 0.755)]:
        ax.annotate("", xy=(x2, 0.3725), xytext=(x1, 0.3725), arrowprops=arr_kw)

    # 202, 203, 204 正交汇聚至 205
    ax.annotate("", xy=(0.3825, 0.490), xytext=(0.3825, 0.440), arrowprops=arr_kw)
    ax.annotate("", xy=(0.6175, 0.490), xytext=(0.6175, 0.440), arrowprops=arr_kw)
    ax.plot([0.850, 0.850], [0.440, 0.5425], **line_kw)
    ax.annotate("", xy=(0.720, 0.5425), xytext=(0.850, 0.5425), arrowprops=arr_kw)

    # 205 正交上送至云侧 301
    mid_y = 0.670
    ax.plot([0.5025, 0.5025], [0.595, mid_y], **line_kw)
    ax.plot([0.1925, 0.5025], [mid_y, mid_y], **line_kw)
    ax.annotate("", xy=(0.1925, 0.725), xytext=(0.1925, mid_y), arrowprops=arr_kw)

    # 301 -> 302 -> 303
    ax.annotate("", xy=(0.367, 0.7975), xytext=(0.325, 0.7975), arrowprops=arr_kw)
    ax.annotate("", xy=(0.675, 0.7975), xytext=(0.632, 0.7975), arrowprops=arr_kw)

    plt.tight_layout()
    plt.savefig(os.path.join(FIG_DIR, "fig_patent_system.png"), dpi=300, bbox_inches="tight")
    plt.close(fig)


def make_flow_fig():
    fig, ax = plt.subplots(figsize=(9.2, 10.8), dpi=300)
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")

    ax.text(0.5, 0.978, "图 2  低压台区线损边界感知自适应降频及对称计量方法主流程图",
            ha="center", va="center", fontsize=11.8, fontweight="bold")

    steps = [
        (0.11, 0.875, 0.78, 0.072, "S1  边端本地采集与跨日环形缓存：维护 15 min 净功率扩展序列并分路为受电与反送通道"),
        (0.11, 0.768, 0.78, 0.072, "S2  通道分级路由与完整性门控：表码完整走 Level 0 直读；受限或中断转 Level 1（缺测兜底 15 min）"),
        (0.11, 0.652, 0.78, 0.080, "S3  中心窗块平均与日界半窗不对称标量计算：\n计算粗步长中心窗节点及首尾零点半窗精确校正标量 ΔE_bnd(d)、ΔE_bnd(d+1)"),
        (0.11, 0.522, 0.78, 0.094, "S4  三级边界感知自适应降频封装（按协议能力择一执行）：\nMode A 精确边界残差闭环回退 15 min 统一重算 | Mode B 零点附带单标量零误差配平\n| Mode C 日间粗窗与日界 15 min 零滞后无缝变步长加密（可选叠加聚合级 Top-K 协同）"),
        (0.11, 0.402, 0.78, 0.084, "S5  供售双侧四维对称契约校验网关：\n核验算子对称(统一梯形)、网格对称、零相位对齐与边界完整；失配则拦截并强制对齐至 15 min 细网格"),
        (0.11, 0.282, 0.78, 0.084, "S6  云侧无偏置电量重建与台区画像动态置信带计算：\n结合有效户数缩放、历史滚动残差、当日实时边界误差与硬件底噪合成动态置信带"),
        (0.11, 0.155, 0.78, 0.090, "S7  跨日多日抵消二级异常分流：\n单日偏离落于置信带内判统计扰动；单日越限但连续 3 日累计回正则判跨日转移假异常自动脱敏；\n单日与 3 日累计双重越限确认为真实持续异常"),
        (0.15, 0.035, 0.70, 0.080, "输出：经对称校验的台区日电量、同期线损率审计结果\n及真/假异常分流与运维派单指令"),
    ]
    arr_kw = dict(arrowstyle="-|>", color="#111827", lw=1.5, mutation_scale=13, zorder=2)
    for i, (x, y, w, h, txt) in enumerate(steps):
        fc = "#f3f4f6" if i == len(steps) - 1 else "#ffffff"
        draw_box(ax, x, y, w, h, txt, fc=fc, lw=1.8 if i == len(steps) - 1 else 1.35, fs=8.7, bold=(i == len(steps) - 1), pad=0.005)
        if i > 0:
            prev_y = steps[i - 1][1]
            ax.annotate("", xy=(0.5, y + h), xytext=(0.5, prev_y), arrowprops=arr_kw)

    plt.tight_layout()
    plt.savefig(os.path.join(FIG_DIR, "fig_patent_flow.png"), dpi=300, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    make_system_fig()
    make_flow_fig()
    print("Regenerated clean orthogonal patent figures.")
