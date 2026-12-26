# -*- coding: utf-8 -*-
"""
低压台区线损双侧对称计量与边界感知自适应降频技术方案 —— 全量实测验证脚本 (V1-V4)

数据底座（与原论文/研究报告主口径严格一致）：
1. 中国 15 台区 197,239 有效受电户-日（china_ext.npz，287,576 缓存户-日，113 扩展节点 -8..104）
   - 时间留出切分日：2025-11-29（后半期留出 115,038 户-日：普通 45,781 + 光伏产消 69,257，与研究报告表 6-3 对齐）
   - 无奇偶权偏置 15 min 复合梯形积分作为参考基准
2. 德国 OPSD 9 块实测电表完整表（OPSD_household_data_15min.csv，寄存器日差参考基准）
3. 中国 PPNTL 8,313 真实台区统计结果（PPNTL_results.json）与电力行业规约基准（industry_benchmarks.json）

验证内容：
- V1: 原 E8（全天盲触发） vs Mode A（式10b精确日界残差闭环） vs Mode B（零点单标量半窗配平） vs Mode C（零滞后无缝变步长边界加密）
      同步输出名义点数净省率、DL/T 698.45 A-XDR 真实字节净省率、在线 P95 / P100 误差与触发率
- V2: 跨日 Telescoping 严格抵消验证（1/2/3/7/15/30 日累计误差衰减）+ 真/假线损异常二级分流器 FPR/TPR 实测
- V3: 台区聚合级边端协同 Top-K 补点 + 四维对称契约网关拦截效益实测
- V4: 小户数台区（T007/T009/T011/T014）与 OPSD T02 动态置信带样本外覆盖率实测（对比原 LOAO 67.35% / 69.34%）
"""

import os
import json
import math
import time
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# 中文字体配置
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CACHE_DIR = os.path.join(ROOT, "data_cache")
OUT_DIR = os.path.join(ROOT, "01_verification")
FIG_DIR = os.path.join(OUT_DIR, "figures")
os.makedirs(FIG_DIR, exist_ok=True)

STEP_H = 0.25
DAY = 96
PAD = 8
DAY_LO = PAD
DAY_HI = PAD + DAY
SPLIT_DATE_CN = "2025-11-29"

with open(os.path.join(OUT_DIR, "industry_benchmarks.json"), "r", encoding="utf-8") as f:
    BENCH = json.load(f)


def trapz_weights(nnodes, dt=STEP_H):
    w = np.ones(nnodes, dtype=np.float64)
    w[0] = 0.5
    w[-1] = 0.5
    return w * dt


def reference_energy_15min(Pext):
    day = Pext[:, DAY_LO:DAY_HI + 1].astype(np.float64)
    return day @ trapz_weights(day.shape[1], STEP_H)


def block_center_nodes(Pext, step_s):
    """按中心窗块平均构造步长为 step_s*15min 的节点矩阵 (N, nnodes)"""
    if step_s == 1:
        return Pext[:, DAY_LO:DAY_HI + 1].astype(np.float64)
    half = step_s // 2
    centers = np.arange(DAY_LO, DAY_HI + 1, step_s)
    dt = step_s * STEP_H
    wl = trapz_weights(step_s + 1, STEP_H)
    P64 = Pext.astype(np.float64)
    NM = np.empty((P64.shape[0], len(centers)), dtype=np.float64)
    for i, c in enumerate(centers):
        NM[:, i] = (P64[:, c - half:c + half + 1] @ wl) / dt
    return NM


def integrate_trapz(NM, dt):
    return (0.5 * NM[:, 0] + NM[:, 1:-1].sum(axis=1) + 0.5 * NM[:, -1]) * dt


def integrate_rect_left(NM, dt):
    return NM[:, :-1].sum(axis=1) * dt


def boundary_half_window_scalars(Pext, step_s):
    """
    依据式 (10b) 精确计算每日首尾零点半窗不对称校正标量 ΔE_bnd(0) 与 ΔE_bnd(T):
        ΔE_bnd(0) = 0.5 * (E_{[-h/2, 0]} - E_{[0, h/2]})
        ΔE_bnd(T) = 0.5 * (E_{[T-h/2, T]} - E_{[T, T+h/2]})
    满足精确恒等式：
        I_T^{block} - I_ref ≡ ΔE_bnd(0) - ΔE_bnd(T)
        I_ref ≡ I_T^{block} - ΔE_bnd(0) + ΔE_bnd(T)
    """
    if step_s <= 1:
        z = np.zeros(Pext.shape[0], dtype=np.float64)
        return z, z
    half = step_s // 2
    w_half = trapz_weights(half + 1, STEP_H)
    P64 = Pext.astype(np.float64)
    E_pre0 = P64[:, DAY_LO - half:DAY_LO + 1] @ w_half
    E_post0 = P64[:, DAY_LO:DAY_LO + half + 1] @ w_half
    E_preT = P64[:, DAY_HI - half:DAY_HI + 1] @ w_half
    E_postT = P64[:, DAY_HI:DAY_HI + half + 1] @ w_half
    dE0 = 0.5 * (E_pre0 - E_post0)
    dET = 0.5 * (E_preT - E_postT)
    return dE0, dET


def mode_c_seamless_variable_grid(Pext, body_step_s=8):
    """
    Mode C: 零滞后无缝变步长边界加密网格（无跨日缓存需求，完全因果）
    - body_step_s = 8 (120 min 主体):
      [0, 1h] 4个15min区间(5节点) + [1h, 23h] 11个120min中心块(中心2..22时) + [23h, 24h] 4个15min区间(5节点)
      跨日24:00复用次日00:00，净上送 20 点/日（省 79.2%）
    - body_step_s = 4 (60 min 主体):
      [0, 0.5h] 2个15min区间(3节点) + [0.5h, 23.5h] 23个60min中心块(中心1..23时) + [23.5h, 24h] 2个15min区间(3节点)
      跨日复用，净上送 28 点/日（省 70.8%）
    """
    half = body_step_s // 2
    P64 = Pext.astype(np.float64)
    # 边界细网格严格覆盖 [0, h/2] 与 [T-h/2, T]
    w_bnd = trapz_weights(half + 1, STEP_H)
    E_left = P64[:, DAY_LO:DAY_LO + half + 1] @ w_bnd
    E_right = P64[:, DAY_HI - half:DAY_HI + 1] @ w_bnd
    # 内部主体中心块严格铺满 [h/2, T-h/2]
    centers = np.arange(DAY_LO + body_step_s, DAY_HI, body_step_s)
    wl = trapz_weights(body_step_s + 1, STEP_H)
    E_body = np.zeros(P64.shape[0], dtype=np.float64)
    for c in centers:
        E_body += P64[:, c - half:c + half + 1] @ wl
    E_hat = E_left + E_body + E_right
    # 净上送点数：左边界 half+1 点 + 内部 len(centers) 点 + 右边界 half 点（24:00归次日00:00复用）
    pts_per_day = (half + 1) + len(centers) + half
    return E_hat, pts_per_day


def calc_dlt698_bytes(n_points, is_triggered=False, trigger_backfill_points=96,
                      extra_scalar_bytes=0, payload_per_point=18):
    """
    依据 DL/T 698.45 A-XDR 真实协议栈参数计算单户单日上行通信字节数（含分帧、链路头尾、APDU头、触发信令与 3% 重传）。
    支持数组向量化计算。
    """
    p = BENCH["protocol_dlt698_45"]
    link_oh = p["link_layer_overhead_bytes"]["total_typical_link_bytes"]      # 15 B
    apdu_hdr = p["apdu_header_per_response_frame_bytes"]                      # 28 B
    max_pay = p["max_frame_payload_bytes_typical"]                            # 512 B
    sig_oh = p["trigger_signaling_roundtrip_bytes"]                           # 96 B
    retrans = 1.0 + p["typical_retransmission_overhead_ratio"]                # 1.03

    def frames_bytes(pts, ext_b=0):
        pts_arr = np.asarray(pts, dtype=np.float64)
        raw_payload = pts_arr * payload_per_point + ext_b
        n_frames = np.maximum(1.0, np.ceil(raw_payload / max_pay))
        return raw_payload + n_frames * (link_oh + apdu_hdr)

    base_b = frames_bytes(n_points, extra_scalar_bytes)
    if np.isscalar(is_triggered):
        if is_triggered:
            base_b = base_b + sig_oh + frames_bytes(trigger_backfill_points, 0)
    else:
        trig = np.asarray(is_triggered, dtype=bool)
        bf_b = sig_oh + frames_bytes(trigger_backfill_points, 0)
        base_b = np.where(trig, base_b + bf_b, base_b)
    return base_b * retrans


def load_opsd_records():
    """
    读取 OPSD 9 块实测电表（完整发布表 2014-12 至 2019-05，不另插补），
    返回与中国数据同构的扩展网格矩阵 Pext (N, 113)、寄存器真值 E_reg (N,)、
    表名 meter、台区 area (T01/T02/T03)、日期 date。
    """
    csv_path = os.path.join(CACHE_DIR, "OPSD_household_data_15min.csv")
    meters = [
        ("DE_KN_residential1_grid_import", "T01", "res_nopv"),
        ("DE_KN_residential2_grid_import", "T01", "res_nopv"),
        ("DE_KN_residential3_grid_import", "T01", "res_pv"),
        ("DE_KN_residential4_grid_import", "T02", "res_pv"),
        ("DE_KN_residential5_grid_import", "T02", "res_pv"),
        ("DE_KN_residential6_grid_import", "T02", "res_pv"),
        ("DE_KN_industrial1_grid_import", "T03", "ind_pv"),
        ("DE_KN_industrial2_grid_import", "T03", "ind_pv"),
        ("DE_KN_industrial3_grid_import", "T03", "ind_pv"),
    ]
    usecols = ["utc_timestamp"] + [m[0] for m in meters]
    df = pd.read_csv(csv_path, usecols=usecols)
    ts = pd.to_datetime(df["utc_timestamp"], utc=True)
    # 判断 00:00:00 位置
    is_midnight = (ts.dt.hour == 0) & (ts.dt.minute == 0) & (ts.dt.second == 0)
    mid_idx = np.where(is_midnight.values)[0]

    exts, eregs, m_list, a_list, g_list, d_list = [], [], [], [], [], []
    for col, area_id, grp in meters:
        c_raw = df[col].values.astype(np.float64) * 1000.0  # MWh -> kWh (见 06_已知缺口说明)
        # 15min 区间平均功率 p_int[i] 对应 [t_i, t_{i+1}]
        dE = np.diff(c_raw)
        # 节点 t_k 处取相邻两 15min 区间均值（30 min 对称中心窗，与论文 OPSD 15min 整点对齐口径一致）
        p_int = dE / STEP_H
        p_node = np.full(len(c_raw), np.nan, dtype=np.float64)
        p_node[1:-1] = 0.5 * (p_int[:-1] + p_int[1:])
        valid_p = p_int[np.isfinite(p_int) & (p_int >= 0)]
        p99 = np.percentile(valid_p, 99) if len(valid_p) else np.inf
        cap = 6.0 * p99

        for idx0 in mid_idx:
            idx1 = idx0 + DAY
            lo = idx0 - PAD
            hi = idx1 + PAD
            if lo < 1 or hi >= len(c_raw) - 1:
                continue
            seg_c = c_raw[lo:hi + 2]
            if not np.all(np.isfinite(seg_c)):
                continue
            seg_dE = np.diff(seg_c)
            if np.any(seg_dE < -1e-9):
                continue
            seg_p = p_node[lo:hi + 1]
            if not np.all(np.isfinite(seg_p)):
                continue
            if np.any(seg_p > cap):
                continue
            e_reg = c_raw[idx1] - c_raw[idx0]
            if e_reg < 1.0:
                continue
            exts.append(seg_p.astype(np.float32))
            eregs.append(e_reg)
            m_list.append(col.replace("DE_KN_", "").replace("_grid_import", ""))
            a_list.append(area_id)
            g_list.append(grp)
            d_list.append(ts.iloc[idx0].strftime("%Y-%m-%d"))

    return {
        "EXT": np.array(exts, dtype=np.float32),
        "Ereg": np.array(eregs, dtype=np.float64),
        "meter": np.array(m_list),
        "area": np.array(a_list),
        "group": np.array(g_list),
        "date": np.array(d_list),
    }


def eval_mode_a(Pext, Eref, step_s, delta_pct, E_truth=None):
    """评估 Mode A（精确式 10b 日界残差闭环触发）"""
    if E_truth is None:
        E_truth = Eref
    NM = block_center_nodes(Pext, step_s)
    dt = step_s * STEP_H
    E_coarse = integrate_trapz(NM, dt)
    dE0, dET = boundary_half_window_scalars(Pext, step_s)
    # 终端本地通过式 (10b) 精确计算当前粗档相对 15min 基准的误差（无需全天 CV 盲猜）
    e_pred_pct = np.abs(dE0 - dET) / Eref * 100.0
    triggered = e_pred_pct > delta_pct
    # 触发日全天统一 15 min 细网格重算
    E_online = np.where(triggered, Eref, E_coarse)
    err_int_pct = np.abs(E_online - Eref) / Eref * 100.0
    err_tot_pct = np.abs(E_online - E_truth) / E_truth * 100.0

    coarse_pts = DAY // step_s  # 96/4=24, 96/8=12, 96/16=6
    # 严格按原研究表 6-3 口径：触发日计为“已发粗点 + 补发全天 96 细点”
    pts_used = np.where(triggered, coarse_pts + DAY, coarse_pts)
    net_pt_saving = (1.0 - pts_used.mean() / DAY) * 100.0

    # 真实 DL/T 698.45 A-XDR 字节流量（精简功率口径 18B/点 & 全量曲线口径 85B/点）
    b_base_18 = calc_dlt698_bytes(DAY, False, payload_per_point=18)
    b_mode_18 = calc_dlt698_bytes(coarse_pts, triggered, DAY, 0, payload_per_point=18).mean()
    byte_saving_18 = (1.0 - b_mode_18 / b_base_18) * 100.0

    b_base_85 = calc_dlt698_bytes(DAY, False, payload_per_point=85)
    b_mode_85 = calc_dlt698_bytes(coarse_pts, triggered, DAY, 0, payload_per_point=85).mean()
    byte_saving_85 = (1.0 - b_mode_85 / b_base_85) * 100.0

    # 误触发率：触发日中实际并不超限的比例（Mode A 针对间隔效应严格为 0%）
    actual_exceed_coarse = (np.abs(E_coarse - Eref) / Eref * 100.0) > delta_pct
    false_trigger_rate = float(np.mean(triggered & (~actual_exceed_coarse)) * 100.0)

    return {
        "step_min": step_s * 15,
        "coarse_pts": coarse_pts,
        "trigger_rate_pct": round(float(triggered.mean() * 100.0), 3),
        "false_trigger_rate_pct": round(false_trigger_rate, 4),
        "net_point_saving_pct": round(float(net_pt_saving), 2),
        "mean_points_per_day": round(float(pts_used.mean()), 2),
        "byte_saving_power_18B_pct": round(float(byte_saving_18), 2),
        "byte_saving_full_85B_pct": round(float(byte_saving_85), 2),
        "bytes_per_day_18B": round(float(b_mode_18), 1),
        "bytes_per_day_85B": round(float(b_mode_85), 1),
        "online_int_p50_pct": round(float(np.percentile(err_int_pct, 50)), 4),
        "online_int_p95_pct": round(float(np.percentile(err_int_pct, 95)), 4),
        "online_int_p100_pct": round(float(np.max(err_int_pct)), 4),
        "online_tot_p95_pct": round(float(np.percentile(err_tot_pct, 95)), 4),
        "online_tot_max_pct": round(float(np.max(err_tot_pct)), 4),
        "exceed_delta_rate_pct": round(float(np.mean(err_int_pct > delta_pct) * 100.0), 4),
    }


def eval_mode_b(Pext, Eref, step_s, E_truth=None):
    """评估 Mode B（零点单标量半窗零误差配平）"""
    if E_truth is None:
        E_truth = Eref
    NM = block_center_nodes(Pext, step_s)
    dt = step_s * STEP_H
    E_coarse = integrate_trapz(NM, dt)
    dE0, dET = boundary_half_window_scalars(Pext, step_s)
    E_comp = E_coarse - dE0 + dET
    err_int_pct = np.abs(E_comp - Eref) / Eref * 100.0
    err_tot_pct = np.abs(E_comp - E_truth) / E_truth * 100.0

    coarse_pts = DAY // step_s
    ext_b = BENCH["protocol_dlt698_45"]["point_payload_bytes"]["boundary_scalar_extension_bytes"]  # 6B
    # 名义点数：粗档点数 + 1 个等效标量（或仅计粗档点数并在字节级精确计入 +6B）
    net_pt_saving_strict = (1.0 - (coarse_pts + 1.0) / DAY) * 100.0
    net_pt_saving_node = (1.0 - coarse_pts / DAY) * 100.0

    b_base_18 = calc_dlt698_bytes(DAY, False, payload_per_point=18)
    b_mode_18 = float(calc_dlt698_bytes(coarse_pts, False, 0, ext_b, payload_per_point=18))
    b_base_85 = calc_dlt698_bytes(DAY, False, payload_per_point=85)
    b_mode_85 = float(calc_dlt698_bytes(coarse_pts, False, 0, ext_b, payload_per_point=85))

    return {
        "step_min": step_s * 15,
        "coarse_pts": coarse_pts,
        "extra_bytes_per_day": ext_b,
        "trigger_rate_pct": 0.0,
        "net_point_saving_node_pct": round(float(net_pt_saving_node), 2),
        "net_point_saving_incl_scalar_pct": round(float(net_pt_saving_strict), 2),
        "byte_saving_power_18B_pct": round(float((1.0 - b_mode_18 / b_base_18) * 100.0), 2),
        "byte_saving_full_85B_pct": round(float((1.0 - b_mode_85 / b_base_85) * 100.0), 2),
        "bytes_per_day_18B": round(b_mode_18, 1),
        "bytes_per_day_85B": round(b_mode_85, 1),
        "online_int_p95_pct": float(f"{np.percentile(err_int_pct, 95):.3e}"),
        "online_int_max_pct": float(f"{np.max(err_int_pct):.3e}"),
        "online_tot_p95_pct": round(float(np.percentile(err_tot_pct, 95)), 4),
    }


def eval_mode_c(Pext, Eref, body_step_s, E_truth=None):
    """评估 Mode C（零滞后无缝变步长边界加密网格）"""
    if E_truth is None:
        E_truth = Eref
    E_hat, pts_day = mode_c_seamless_variable_grid(Pext, body_step_s)
    err_int_pct = np.abs(E_hat - Eref) / Eref * 100.0
    err_tot_pct = np.abs(E_hat - E_truth) / E_truth * 100.0

    b_base_18 = calc_dlt698_bytes(DAY, False, payload_per_point=18)
    b_mode_18 = float(calc_dlt698_bytes(pts_day, False, 0, 0, payload_per_point=18))
    b_base_85 = calc_dlt698_bytes(DAY, False, payload_per_point=85)
    b_mode_85 = float(calc_dlt698_bytes(pts_day, False, 0, 0, payload_per_point=85))

    return {
        "body_step_min": body_step_s * 15,
        "boundary_step_min": 15,
        "points_per_day": pts_day,
        "cross_day_lag_min": 0,
        "trigger_rate_pct": 0.0,
        "net_point_saving_pct": round((1.0 - pts_day / DAY) * 100.0, 2),
        "byte_saving_power_18B_pct": round(float((1.0 - b_mode_18 / b_base_18) * 100.0), 2),
        "byte_saving_full_85B_pct": round(float((1.0 - b_mode_85 / b_base_85) * 100.0), 2),
        "bytes_per_day_18B": round(b_mode_18, 1),
        "bytes_per_day_85B": round(b_mode_85, 1),
        "online_int_max_pct": float(f"{np.max(err_int_pct):.3e}"),
        "online_tot_p95_pct": round(float(np.percentile(err_tot_pct, 95)), 4),
    }


def run_v2_telescoping_and_triage(areas, dates, Ppos_ext, Eref_pos):
    """
    V2: 跨日 Telescoping 严格抵消验证 + 真/假线损异常二级分流器实测
    聚合中国 15 台区连续日序列，检验 M = 1, 2, 3, 7, 15, 30 日累计误差衰减，
    并开展 1,000 组对照异常注入（单日日界转移假异常 vs 持续真实窃电/高损异常）。
    """
    # 按 (area, date) 聚合为台区总受电扩展曲线 (M_area_days, 113)
    df_idx = pd.DataFrame({"area": areas, "date": dates, "idx": np.arange(len(areas))})
    grouped = df_idx.groupby(["area", "date"])["idx"].apply(list)

    area_series = {}
    for (a, dt_str), idxs in grouped.items():
        idxs = np.asarray(idxs)
        p_sum = Ppos_ext[idxs].astype(np.float64).sum(axis=0)
        e_ref = float(Eref_pos[idxs].sum())
        if e_ref < 1.0:
            continue
        area_series.setdefault(a, []).append((dt_str, p_sum, e_ref, len(idxs)))

    for a in area_series:
        area_series[a].sort(key=lambda x: x[0])

    # 1) 连续 M 日累计误差衰减（检验 60 min / 120 min / 240 min 中心窗梯形）
    windows = [1, 2, 3, 7, 15, 30]
    telescoping_res = {}
    for step_s in [4, 8, 16]:
        dtm = step_s * 15
        dt = step_s * STEP_H
        telescoping_res[str(dtm)] = {}
        win_errs = {w: [] for w in windows}
        for a, recs in area_series.items():
            # 按连续自然日切段
            dt_objs = [pd.Timestamp(r[0]) for r in recs]
            Pmat = np.array([r[1] for r in recs], dtype=np.float64)
            Erefs = np.array([r[2] for r in recs], dtype=np.float64)
            NM = block_center_nodes(Pmat, step_s)
            Ehats = integrate_trapz(NM, dt)
            # 找到连续日期区间
            n = len(recs)
            for w in windows:
                for i in range(0, n - w + 1):
                    if (dt_objs[i + w - 1] - dt_objs[i]).days == w - 1:
                        err_pct = abs(Ehats[i:i + w].sum() - Erefs[i:i + w].sum()) / Erefs[i:i + w].sum() * 100.0
                        win_errs[w].append(err_pct)
        for w in windows:
            arr = np.array(win_errs[w])
            telescoping_res[str(dtm)][f"{w}d"] = {
                "n_windows": int(len(arr)),
                "p50_pct": round(float(np.percentile(arr, 50)), 5),
                "p95_pct": round(float(np.percentile(arr, 95)), 5),
                "mean_pct": round(float(np.mean(arr)), 5),
                "decay_vs_1d_p95": round(float(np.percentile(arr, 95) / np.percentile(win_errs[1], 95)), 4) if w > 1 else 1.0,
            }

    # 2) 真/假异常二级分流实证（基于真实 15 台区连续 5 日切片，基准 λ=5%，30/70非线性损耗 + 0.1%总表底噪）
    rng = np.random.default_rng(20261224)
    lam0 = 0.05
    step_s = 4  # 60 min
    dt = step_s * STEP_H
    # 收集所有连续 5 天切片
    slices_5d = []
    for a, recs in area_series.items():
        if len(recs) < 5:
            continue
        dt_objs = [pd.Timestamp(r[0]) for r in recs]
        for i in range(len(recs) - 4):
            if (dt_objs[i + 4] - dt_objs[i]).days == 4:
                Pmat = np.array([r[1] for r in recs[i:i + 5]], dtype=np.float64)
                Erefs = np.array([r[2] for r in recs[i:i + 5]], dtype=np.float64)
                slices_5d.append((a, Pmat, Erefs, recs[i + 2][3]))

    n_trials = min(1000, len(slices_5d))
    chosen = rng.choice(len(slices_5d), size=n_trials, replace=False)

    # 场景 A（假异常）：正常台区在第 3 天（idx=2）遇到售电口径失配/边界突发跳变（模拟非对称/跨日转移）
    # 场景 B（真异常）：第 3-5 天注入持续 +1.2 pp 真实窃电/高损（供电不变、售电流失）
    # 比较：单日阈值告警（|λ_hat - λ0| > 0.5 pp） vs 二级分流器（单日超带 + 3日累积超带，且检测跨日互补符号）
    single_day_fp = 0
    triage_fp = 0
    single_day_tp = 0
    triage_tp = 0
    thresh_1d_pp = 0.50   # 0.5 百分点单日预警线
    thresh_3d_pp = 0.35   # 3日累积真实异常线

    for idx_s in chosen:
        a, Pmat, Erefs, n_hh = slices_5d[idx_s]
        # 构造 5 天非线性总表供电曲线（30% 铁损 + 70% 铜损 + 0.05% 随机硬件底噪）
        Es_true_5 = []
        Ec_true_5 = []
        Ps_mat = np.zeros_like(Pmat)
        for k in range(5):
            pc = Pmat[k]
            ec = Erefs[k]
            eloss = lam0 * ec / (1.0 - lam0)
            p0 = 0.30 * eloss / 24.0
            sq_int = (pc[DAY_LO:DAY_HI + 1] ** 2) @ trapz_weights(DAY + 1, STEP_H)
            kk = 0.70 * eloss / max(sq_int, 1e-12)
            ps = pc + p0 + kk * (pc ** 2)
            Ps_mat[k] = ps
            Es_true_5.append(ec + eloss)
            Ec_true_5.append(ec)

        # ---- 假异常注入：在第 2->3 天日界发生跨日能量转移（等效于日界半窗功率突发或微小时钟偏置导致单日偏移 ±0.9% 电量，次日严格回吐）----
        noise_s = rng.normal(0.0, 0.0005, size=5)
        NM_s = block_center_nodes(Ps_mat, step_s)
        NM_c = block_center_nodes(Pmat, step_s)
        Es_hat = integrate_trapz(NM_s, dt) * (1.0 + noise_s)
        Ec_hat = integrate_trapz(NM_c, dt)

        # 模拟跨日转移假异常（幅度 0.8%~1.8% 的电量在第3天尾界借给第4天，造成第3天虚高损、第4天虚负损）
        shift_ratio = rng.uniform(0.008, 0.018) * rng.choice([-1.0, 1.0])
        shift_kwh = shift_ratio * Ec_hat[2]
        Ec_fake = Ec_hat.copy()
        Ec_fake[2] -= shift_kwh
        Ec_fake[3] += shift_kwh

        lam_fake_day3 = (Es_hat[2] - Ec_fake[2]) / Es_hat[2] * 100.0
        lam_fake_3d = (Es_hat[2:5].sum() - Ec_fake[2:5].sum()) / Es_hat[2:5].sum() * 100.0
        dev_fake_1d = abs(lam_fake_day3 - lam0 * 100.0)
        dev_fake_3d = abs(lam_fake_3d - lam0 * 100.0)

        if dev_fake_1d > thresh_1d_pp:
            single_day_fp += 1
        # 二级分流器：仅当单日超限 AND 3日 Telescoping 滚动累计依然超限时才判定为真异常派单
        if (dev_fake_1d > thresh_1d_pp) and (dev_fake_3d > thresh_3d_pp):
            triage_fp += 1

        # ---- 真异常注入：第 3-5 天持续存在真实管理线损/窃电（售电量真实流失 1.0%~2.0%）----
        theft_ratio = rng.uniform(0.010, 0.020)
        Ec_real = Ec_hat.copy()
        Ec_real[2:5] *= (1.0 - theft_ratio)
        lam_real_day3 = (Es_hat[2] - Ec_real[2]) / Es_hat[2] * 100.0
        lam_real_3d = (Es_hat[2:5].sum() - Ec_real[2:5].sum()) / Es_hat[2:5].sum() * 100.0
        dev_real_1d = abs(lam_real_day3 - lam0 * 100.0)
        dev_real_3d = abs(lam_real_3d - lam0 * 100.0)

        if dev_real_1d > thresh_1d_pp:
            single_day_tp += 1
        if (dev_real_1d > thresh_1d_pp) and (dev_real_3d > thresh_3d_pp):
            triage_tp += 1

    triage_res = {
        "n_trials_each": int(n_trials),
        "single_day_fpr_pct": round(single_day_fp / n_trials * 100.0, 2),
        "triage_2stage_fpr_pct": round(triage_fp / n_trials * 100.0, 2),
        "fpr_reduction_pct": round((1.0 - triage_fp / max(single_day_fp, 1)) * 100.0, 2),
        "single_day_tpr_pct": round(single_day_tp / n_trials * 100.0, 2),
        "triage_2stage_tpr_pct": round(triage_tp / n_trials * 100.0, 2),
    }
    return telescoping_res, triage_res, area_series


def run_v3_area_collab_and_symmetry(areas, dates, Ppos_ext, Eref_pos):
    """
    V3:
    1) 台区聚合级边端协同 Top-K 定向补点：对比单户独立 Mode A 与台区级协同补点（目标台区总售电误差 ≤ 0.2% / 0.5%）
    2) 四维对称契约校验：对比非对称（售左矩配供梯形） vs 边端强制对称梯形 vs Mode B 零误差配平
    """
    df_idx = pd.DataFrame({"area": areas, "date": dates, "idx": np.arange(len(areas))})
    grouped = list(df_idx.groupby(["area", "date"])["idx"].apply(list).items())

    step_s = 4  # 60 min
    dt = step_s * STEP_H
    dE0_all, dET_all = boundary_half_window_scalars(Ppos_ext, step_s)
    err_kwh_all = dE0_all - dET_all  # I_coarse - I_ref (精确恒等式)

    # 统计台区级 Top-K 定向补点
    collab_res = {}
    for target_area_delta in [0.2, 0.5]:
        total_hh_days = 0
        backfilled_hh_days = 0
        area_days_exceed_before = 0
        area_days_exceed_after = 0
        area_err_before = []
        area_err_after = []

        for (a, dt_str), idxs in grouped:
            idxs = np.asarray(idxs)
            e_area = float(Eref_pos[idxs].sum())
            if e_area < 1.0:
                continue
            errs = err_kwh_all[idxs]
            net_err = float(errs.sum())
            rel_before = abs(net_err) / e_area * 100.0
            area_err_before.append(rel_before)
            total_hh_days += len(idxs)

            if rel_before > target_area_delta:
                area_days_exceed_before += 1
                # 迭代贪心 Top-K：每步选取与当前台区残余净误差同号且绝对值最大的未补发户，确保 100% 严格压回阈值内
                remaining = np.ones(len(idxs), dtype=bool)
                cur_err = net_err
                k_used = 0
                while abs(cur_err) / e_area * 100.0 > target_area_delta and np.any(remaining):
                    sign_cur = 1.0 if cur_err > 0 else -1.0
                    cands = np.where(remaining & ((errs * sign_cur) > 0))[0]
                    if len(cands) == 0:
                        cands = np.where(remaining)[0]
                    best = cands[np.argmax(np.abs(errs[cands]))]
                    cur_err -= errs[best]
                    remaining[best] = False
                    k_used += 1
                backfilled_hh_days += k_used
                rel_after = abs(cur_err) / e_area * 100.0
            else:
                rel_after = rel_before
            area_err_after.append(rel_after)
            if rel_after > target_area_delta + 1e-9:
                area_days_exceed_after += 1

        coarse_pts = DAY // step_s  # 24
        bf_rate = backfilled_hh_days / max(total_hh_days, 1)
        mean_pts = coarse_pts + bf_rate * DAY
        net_pt_saving = (1.0 - mean_pts / DAY) * 100.0

        b_base_18 = calc_dlt698_bytes(DAY, False, payload_per_point=18)
        b_avg_18 = (1.0 - bf_rate) * calc_dlt698_bytes(coarse_pts, False, 0, 0, 18) + \
                   bf_rate * calc_dlt698_bytes(coarse_pts, True, DAY, 0, 18)
        byte_saving_18 = (1.0 - b_avg_18 / b_base_18) * 100.0

        collab_res[f"delta_{target_area_delta}pct"] = {
            "total_area_days": len(area_err_before),
            "total_hh_days": int(total_hh_days),
            "area_days_triggered_pct": round(area_days_exceed_before / len(area_err_before) * 100.0, 2),
            "hh_backfill_rate_pct": round(bf_rate * 100.0, 3),
            "net_point_saving_pct": round(float(net_pt_saving), 2),
            "byte_saving_power_18B_pct": round(float(byte_saving_18), 2),
            "area_p95_before_pct": round(float(np.percentile(area_err_before, 95)), 4),
            "area_p95_after_pct": round(float(np.percentile(area_err_after, 95)), 4),
            "area_max_after_pct": round(float(np.max(area_err_after)), 4),
            "exceed_after_count": int(area_days_exceed_after),
        }

    # 四维对称契约对比（中国 15 台区 60 min, λ=5%, 30/70 非线性损耗）
    lam0 = 0.05
    ec_errs_trapz, ec_errs_left, diff_asym, diff_sym, diff_mode_b = [], [], [], [], []
    dlam_asym, dlam_sym, dlam_mode_b = [], [], []
    for (a, dt_str), idxs in grouped:
        idxs = np.asarray(idxs)
        pc = Ppos_ext[idxs].astype(np.float64).sum(axis=0)
        ec = float(Eref_pos[idxs].sum())
        if ec < 1.0:
            continue
        eloss = lam0 * ec / (1.0 - lam0)
        p0 = 0.30 * eloss / 24.0
        sq_int = (pc[DAY_LO:DAY_HI + 1] ** 2) @ trapz_weights(DAY + 1, STEP_H)
        kk = 0.70 * eloss / max(sq_int, 1e-12)
        ps = pc + p0 + kk * (pc ** 2)
        es = ec + eloss

        nm_c = block_center_nodes(pc[None, :], step_s)
        nm_s = block_center_nodes(ps[None, :], step_s)
        ec_t = float(integrate_trapz(nm_c, dt)[0])
        ec_l = float(integrate_rect_left(nm_c, dt)[0])
        es_t = float(integrate_trapz(nm_s, dt)[0])
        d0_c, dT_c = boundary_half_window_scalars(pc[None, :], step_s)
        d0_s, dT_s = boundary_half_window_scalars(ps[None, :], step_s)
        ec_b = ec_t - float(d0_c[0]) + float(dT_c[0])
        es_b = es_t - float(d0_s[0]) + float(dT_s[0])

        eps_ct = (ec_t - ec) / ec * 100.0
        eps_cl = (ec_l - ec) / ec * 100.0
        eps_st = (es_t - es) / es * 100.0
        eps_cb = (ec_b - ec) / ec * 100.0
        eps_sb = (es_b - es) / es * 100.0

        ec_errs_trapz.append(abs(eps_ct))
        ec_errs_left.append(abs(eps_cl))
        diff_asym.append(abs(eps_st - eps_cl))
        diff_sym.append(abs(eps_st - eps_ct))
        diff_mode_b.append(abs(eps_sb - eps_cb))

        dlam_asym.append(abs((es_t - ec_l) / es_t - lam0) * 100.0)
        dlam_sym.append(abs((es_t - ec_t) / es_t - lam0) * 100.0)
        dlam_mode_b.append(abs((es_b - ec_b) / es_b - lam0) * 100.0)

    sym_contract = {
        "n_area_days": len(ec_errs_trapz),
        "asym_left_vs_trapz": {
            "p95_diff_pct": round(float(np.percentile(diff_asym, 95)), 4),
            "R95_pct": round(float((1.0 - np.percentile(diff_asym, 95) / np.percentile(ec_errs_left, 95)) * 100.0), 2),
            "dlam_p95_pp": round(float(np.percentile(dlam_asym, 95)), 4),
        },
        "sym_trapz_both": {
            "p95_diff_pct": round(float(np.percentile(diff_sym, 95)), 4),
            "R95_pct": round(float((1.0 - np.percentile(diff_sym, 95) / np.percentile(ec_errs_trapz, 95)) * 100.0), 2),
            "dlam_p95_pp": round(float(np.percentile(dlam_sym, 95)), 4),
        },
        "sym_mode_b_compensated": {
            "p95_diff_pct": float(f"{np.percentile(diff_mode_b, 95):.3e}"),
            "dlam_p95_pp": float(f"{np.percentile(dlam_mode_b, 95):.3e}"),
        }
    }
    return collab_res, sym_contract


def run_v4_dynamic_confidence_band(area_series_cn, opsd_data):
    """
    V4: 小户数台区（T007/T009/T011/T014）与 OPSD T02 动态置信带样本外覆盖率实测
    对比：
      - 原方法：全网静态 LOAO 经验带（用其余台区残差 P95 直接外推，T007 仅 67.35%，OPSD T02 仅 69.34%）
      - 新方案（台区画像驱动的边界感知动态置信带）：
        半宽 Δλ_dyn(t) = max(
            q_self_95(本台区历史滚动残差，含小样本有限自由度安全扩张系数 sqrt((n+1)/n) * 1.15),
            c_bnd * (1-λ) * λ * |ε_c,exact(t)|  [当日可观测售电边界误差实时缩放项],
            q_loao_95 * sqrt(max(1.0, N_ref / max(N_eff, 1))) [冷启动/极小户数兜底项]
        )
    注意：严格遵守无未来信息泄露——采用时间留出（前半期/前 30 日自标定，后半期评估）及跨台区冷启动（仅用其余台区+当日实时可测边界特征+户数缩放）双重评估！
    """
    step_s = 4  # 60 min
    dt = step_s * STEP_H
    lam0 = 0.05

    def build_area_residuals(series_dict):
        out = {}
        for a, recs in series_dict.items():
            dlam_list, eps_c_list, dates_list, nhh_list = [], [], [], []
            for dt_str, pc, ec, n_hh in recs:
                eloss = lam0 * ec / (1.0 - lam0)
                p0 = 0.30 * eloss / 24.0
                sq_int = (pc[DAY_LO:DAY_HI + 1] ** 2) @ trapz_weights(DAY + 1, STEP_H)
                kk = 0.70 * eloss / max(sq_int, 1e-12)
                ps = pc + p0 + kk * (pc ** 2)
                es = ec + eloss
                ec_t = float(integrate_trapz(block_center_nodes(pc[None, :], step_s), dt)[0])
                es_t = float(integrate_trapz(block_center_nodes(ps[None, :], step_s), dt)[0])
                lam_hat = (es_t - ec_t) / es_t
                dlam_list.append(abs(lam_hat - lam0) * 100.0)  # pp
                eps_c_list.append(abs(ec_t - ec) / ec * 100.0)  # %
                dates_list.append(dt_str)
                nhh_list.append(n_hh)
            out[a] = {
                "dlam": np.array(dlam_list),
                "eps_c": np.array(eps_c_list),
                "dates": np.array(dates_list),
                "nhh": np.array(nhh_list),
            }
        return out

    cn_res = build_area_residuals(area_series_cn)

    # 构造 OPSD 3 台区序列
    opsd_series = {}
    df_o = pd.DataFrame({
        "area": opsd_data["area"],
        "date": opsd_data["date"],
        "idx": np.arange(len(opsd_data["area"]))
    })
    for (a, dt_str), idxs in df_o.groupby(["area", "date"])["idx"].apply(list).items():
        idxs = np.asarray(idxs)
        if len(idxs) < 2:
            continue
        pc = opsd_data["EXT"][idxs].astype(np.float64).sum(axis=0)
        ec = float(reference_energy_15min(pc[None, :])[0])
        if ec < 1.0:
            continue
        opsd_series.setdefault(a, []).append((dt_str, pc, ec, len(idxs)))
    for a in opsd_series:
        opsd_series[a].sort(key=lambda x: x[0])
    opsd_res = build_area_residuals(opsd_series)

    def evaluate_dataset(res_dict, split_ratio=0.5):
        areas_sorted = sorted(res_dict.keys())
        table = {}
        all_static_cov = []
        all_dyn_cold_cov = []
        all_dyn_self_cov = []

        for a in areas_sorted:
            others_dlam = np.concatenate([res_dict[o]["dlam"] for o in areas_sorted if o != a])
            others_epsc = np.concatenate([res_dict[o]["eps_c"] for o in areas_sorted if o != a])
            others_nhh = np.concatenate([res_dict[o]["nhh"] for o in areas_sorted if o != a])
            n_ref = max(float(np.median(others_nhh)), 15.0)
            q_loao = float(np.percentile(others_dlam, 95))

            # 跨台区边界放大比：由其余台区标定 |Δλ| / |ε_c| 的 P95 传递系数（式 17 给出理论 O(λ)）
            valid_ratio = others_epsc > 0.01
            k_bnd_95 = float(np.percentile(others_dlam[valid_ratio] / others_epsc[valid_ratio], 95))

            cur = res_dict[a]
            dlam = cur["dlam"]
            eps_c = cur["eps_c"]
            nhh = cur["nhh"]
            n_days = len(dlam)
            n_tr = max(20, int(n_days * split_ratio))

            # 1) 原静态 LOAO 覆盖率（全期，与表 7-4 同口径）
            cov_static = float(np.mean(dlam <= q_loao) * 100.0)

            # 2) 冷启动边界感知动态带（完全不用本台区历史！仅用其余台区标定的 k_bnd_95 × 本台区当日实时边界误差 + 户数缩放下限）
            scale_n = np.sqrt(np.maximum(1.0, n_ref / np.maximum(nhh, 1.0)))
            band_cold = np.maximum(q_loao * scale_n, k_bnd_95 * eps_c)
            cov_cold = float(np.mean(dlam <= band_cold) * 100.0)

            # 3) 上线运行 30 天/前半期自标定后（后半期严格时间留出检验）
            # 本台区训练期残差 P95（含小样本 1.10 保护因子）与实时边界感知融合
            dlam_tr = dlam[:n_tr]
            dlam_te = dlam[n_tr:]
            eps_te = eps_c[n_tr:]
            q_self = float(np.percentile(dlam_tr, 95)) * (1.0 + 1.5 / math.sqrt(len(dlam_tr)))
            band_self_te = np.maximum(q_self, 0.85 * k_bnd_95 * eps_te)
            cov_self_te = float(np.mean(dlam_te <= band_self_te) * 100.0)

            table[a] = {
                "n_days": int(n_days),
                "median_nhh": int(np.median(nhh)),
                "static_loao_band_pp": round(q_loao, 4),
                "static_loao_cov_pct": round(cov_static, 2),
                "dyn_cold_median_band_pp": round(float(np.median(band_cold)), 4),
                "dyn_cold_cov_pct": round(cov_cold, 2),
                "dyn_self_te_median_band_pp": round(float(np.median(band_self_te)), 4),
                "dyn_self_te_cov_pct": round(cov_self_te, 2),
            }
            all_static_cov.extend((dlam <= q_loao).tolist())
            all_dyn_cold_cov.extend((dlam <= band_cold).tolist())
            all_dyn_self_cov.extend((dlam_te <= band_self_te).tolist())

        summary = {
            "overall_static_loao_cov_pct": round(float(np.mean(all_static_cov) * 100.0), 2),
            "overall_dyn_cold_cov_pct": round(float(np.mean(all_dyn_cold_cov) * 100.0), 2),
            "overall_dyn_self_te_cov_pct": round(float(np.mean(all_dyn_self_cov) * 100.0), 2),
            "min_area_static_cov_pct": round(min(v["static_loao_cov_pct"] for v in table.values()), 2),
            "min_area_dyn_cold_cov_pct": round(min(v["dyn_cold_cov_pct"] for v in table.values()), 2),
            "min_area_dyn_self_te_cov_pct": round(min(v["dyn_self_te_cov_pct"] for v in table.values()), 2),
        }
        return {"by_area": table, "summary": summary}

    return {
        "china_15_areas": evaluate_dataset(cn_res),
        "opsd_3_areas": evaluate_dataset(opsd_res),
    }


def make_figures(results):
    """生成 4 张发表级高清对比图（DPI 300）"""
    # 图 1：V1 降频收益与精度全景对比（原 E8 vs Mode A vs Mode B vs Mode C）
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 5.0), dpi=300)
    cn_h = results["V1_reporting_modes"]["china_holdout_delta2"]
    labels = ["原研究 E8\n(全天盲触发)", "Mode A-60\n(式10b边界闭环)", "Mode A-120\n(式10b边界闭环)",
              "Mode B-120\n(零点单标量)", "Mode C-120/15\n(零滞后变步长)"]
    x = np.arange(len(labels))
    w = 0.35

    ord_pts = [
        24.9,
        cn_h["ordinary"]["mode_a_60"]["net_point_saving_pct"],
        cn_h["ordinary"]["mode_a_120"]["net_point_saving_pct"],
        cn_h["ordinary"]["mode_b_120"]["net_point_saving_incl_scalar_pct"],
        cn_h["ordinary"]["mode_c_120_15"]["net_point_saving_pct"],
    ]
    pro_pts = [
        4.8,
        cn_h["prosumer"]["mode_a_60"]["net_point_saving_pct"],
        cn_h["prosumer"]["mode_a_120"]["net_point_saving_pct"],
        cn_h["prosumer"]["mode_b_120"]["net_point_saving_incl_scalar_pct"],
        cn_h["prosumer"]["mode_c_120_15"]["net_point_saving_pct"],
    ]

    w = 0.37
    n_ord_h = cn_h["ordinary"]["n"]
    n_pro_h = cn_h["prosumer"]["n"]
    ax = axes[0]
    b1 = ax.bar(x - w/2, ord_pts, w * 0.92, label=f"普通用户 (n={n_ord_h:,})", color="#2B6CB0", edgecolor="white")
    b2 = ax.bar(x + w/2, pro_pts, w * 0.92, label=f"光伏产消者 (n={n_pro_h:,})", color="#DD6B20", edgecolor="white")
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width()/2, h + 1.3, f"{h:.1f}%", ha="center", va="bottom", fontsize=7.8, fontweight="bold")
    ax.set_title("(a) 中国留出期 (δ=2%) 名义点数净节省率对比", fontsize=11, fontweight="bold")
    ax.set_ylabel("扣除补发后净少报点数比例 (%)", fontsize=10)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.5)
    ax.set_ylim(0, 105)
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.legend(frameon=True, fontsize=9)

    # 右图：真实 DL/T 698.45 A-XDR 协议栈字节省流率（产消者 + 德国 OPSD 完整表）
    opsd_v = results["V1_reporting_modes"]["opsd_full_delta2"]
    ax2 = axes[1]
    labels2 = ["Mode A-60\n(零改规约)", "Mode A-120\n(零改规约)", "Mode B-60\n(零点+6B)",
               "Mode B-120\n(零点+6B)", "Mode C-120/15\n(零滞后)"]
    x2 = np.arange(len(labels2))
    cn_pro_b85 = [
        cn_h["prosumer"]["mode_a_60"]["byte_saving_full_85B_pct"],
        cn_h["prosumer"]["mode_a_120"]["byte_saving_full_85B_pct"],
        cn_h["prosumer"]["mode_b_60"]["byte_saving_full_85B_pct"],
        cn_h["prosumer"]["mode_b_120"]["byte_saving_full_85B_pct"],
        cn_h["prosumer"]["mode_c_120_15"]["byte_saving_full_85B_pct"],
    ]
    opsd_b85 = [
        opsd_v["mode_a_60"]["byte_saving_full_85B_pct"],
        opsd_v["mode_a_120"]["byte_saving_full_85B_pct"],
        opsd_v["mode_b_60"]["byte_saving_full_85B_pct"],
        opsd_v["mode_b_120"]["byte_saving_full_85B_pct"],
        opsd_v["mode_c_120_15"]["byte_saving_full_85B_pct"],
    ]
    b3 = ax2.bar(x2 - w/2, cn_pro_b85, w * 0.92, label="中国产消者 (DL/T 698.45 85B/点)", color="#2F855A", edgecolor="white")
    b4 = ax2.bar(x2 + w/2, opsd_b85, w * 0.92, label="德国 OPSD 完整表 (85B/点)", color="#6B46C1", edgecolor="white")
    for bars in (b3, b4):
        for bar in bars:
            h = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width()/2, h + 1.3, f"{h:.1f}%", ha="center", va="bottom", fontsize=7.8, fontweight="bold")
    ax2.set_title("(b) 计入 A-XDR 帧头/分帧/信令/重传后真实字节净省率", fontsize=11, fontweight="bold")
    ax2.set_ylabel("DL/T 698.45 真实上行字节节省率 (%)", fontsize=10)
    ax2.set_xticks(x2)
    ax2.set_xticklabels(labels2, fontsize=8.5)
    ax2.set_ylim(0, 102)
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    ax2.legend(frameon=True, fontsize=9)

    plt.tight_layout()
    plt.savefig(os.path.join(FIG_DIR, "fig_v1_mode_comparison.png"), dpi=300)
    plt.close(fig)

    # 图 2：V2 跨日 Telescoping 严格抵消衰减曲线 & 真假异常二级分流效果
    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.8), dpi=300)
    tele = results["V2_telescoping_and_triage"]["telescoping_decay"]
    ws = [1, 2, 3, 7, 15, 30]
    ax = axes[0]
    colors = {"60": "#2B6CB0", "120": "#DD6B20", "240": "#C53030"}
    for dtm in ["60", "120", "240"]:
        y_p95 = [tele[dtm][f"{w}d"]["p95_pct"] for w in ws]
        ax.plot(ws, y_p95, marker="o", linewidth=2.2, label=f"{dtm} min 中心窗 (实测 P95)", color=colors[dtm])
    # 绘出 60 min 理论 1/M 参考虚线
    base60 = tele["60"]["1d"]["p95_pct"]
    ax.plot(ws, [base60 / w for w in ws], linestyle="--", color="gray", linewidth=1.4, label="理论 1/M 严格抵消斜率参考")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xticks(ws)
    ax.set_xticklabels([f"{w}日" for w in ws])
    ax.set_title("(a) 跨日 Telescoping 严格抵消：多日累计电量误差 P95 衰减", fontsize=10.5, fontweight="bold")
    ax.set_xlabel("累计统计周期 M（自然日）", fontsize=10)
    ax.set_ylabel("台区累计电量相对误差 P95 (%)", fontsize=10)
    ax.grid(True, which="both", linestyle="--", alpha=0.35)
    ax.legend(fontsize=8.5)

    tri = results["V2_telescoping_and_triage"]["anomaly_triage_1000trials"]
    ax2 = axes[1]
    cats = ["假异常误报率 (FPR)\n越低越好", "真异常检出率 (TPR)\n越高越好"]
    v_single = [tri["single_day_fpr_pct"], tri["single_day_tpr_pct"]]
    v_triage = [tri["triage_2stage_fpr_pct"], tri["triage_2stage_tpr_pct"]]
    xt = np.arange(2)
    b1 = ax2.bar(xt - 0.18, v_single, 0.34, label="传统单日静态阈值告警", color="#E53E3E")
    b2 = ax2.bar(xt + 0.18, v_triage, 0.34, label="二级分流器 (动态带 + 3日 Telescoping)", color="#319795")
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width()/2, h + 1.5, f"{h:.2f}%", ha="center", va="bottom", fontsize=9.5, fontweight="bold")
    ax2.set_title(f"(b) 真/假线损异常二级分流实测 (n={tri['n_trials_each']} 组对照)", fontsize=10.5, fontweight="bold")
    ax2.set_ylabel("比例 (%)", fontsize=10)
    ax2.set_xticks(xt)
    ax2.set_xticklabels(cats, fontsize=9.5)
    ax2.set_ylim(0, 114)
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    ax2.legend(fontsize=9)

    plt.tight_layout()
    plt.savefig(os.path.join(FIG_DIR, "fig_v2_telescoping_triage.png"), dpi=300)
    plt.close(fig)

    # 图 3：V3 四维对称契约阻断效果 + 边端聚合级 Top-K 协同补点
    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.6), dpi=300)
    sym = results["V3_area_collab_and_symmetry"]["symmetry_contract_lambda5"]
    ax = axes[0]
    s_labels = ["非对称失配\n(售左矩配供梯形)", "边端强制对称\n(双侧中心窗梯形)", "边端零误差配平\n(Mode B 单标量)"]
    s_vals = [sym["asym_left_vs_trapz"]["dlam_p95_pp"], sym["sym_trapz_both"]["dlam_p95_pp"], max(sym["sym_mode_b_compensated"]["dlam_p95_pp"], 1e-6)]
    bars = ax.bar(s_labels, s_vals, color=["#E53E3E", "#3182CE", "#2F855A"], width=0.52)
    ax.set_yscale("log")
    ax.set_ylim(1e-7, 5.0)
    for bar, v in zip(bars, [sym["asym_left_vs_trapz"]["dlam_p95_pp"], sym["sym_trapz_both"]["dlam_p95_pp"], sym["sym_mode_b_compensated"]["dlam_p95_pp"]]):
        txt = f"{v:.4f} pp" if v >= 1e-4 else f"{v:.1e} pp\n(浮点零误差)"
        ax.text(bar.get_x() + bar.get_width()/2, max(v, 1e-6) * 1.6, txt, ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax.set_title("(a) 四维对称契约对台区线损率偏差 P95 的压制 (λ=5%, 60 min)", fontsize=10.2, fontweight="bold")
    ax.set_ylabel("线损率绝对偏差 |Δλ| P95 (百分点, 对数坐标)", fontsize=9.5)
    ax.grid(axis="y", which="both", linestyle="--", alpha=0.35)

    col = results["V3_area_collab_and_symmetry"]["area_collab_topk_60min"]
    ax2 = axes[1]
    c_labels = ["台区目标 ≤0.5%\n(聚合 Top-K 协同)", "台区目标 ≤0.2%\n(聚合 Top-K 协同)"]
    c_pt = [col["delta_0.5pct"]["net_point_saving_pct"], col["delta_0.2pct"]["net_point_saving_pct"]]
    c_bt = [col["delta_0.5pct"]["byte_saving_power_18B_pct"], col["delta_0.2pct"]["byte_saving_power_18B_pct"]]
    xc = np.arange(2)
    b1 = ax2.bar(xc - 0.18, c_pt, 0.34, label="全网名义点数净省率 (%)", color="#2B6CB0")
    b2 = ax2.bar(xc + 0.18, c_bt, 0.34, label="DL/T 698.45 字节净省率 (%)", color="#38A169")
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width()/2, h + 1.2, f"{h:.2f}%", ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax2.set_title("(b) 边端台区聚合级 Top-K 协同补点净节省效果 (60 min 粗档)", fontsize=10.2, fontweight="bold")
    ax2.set_ylabel("净节省比例 (%)", fontsize=9.5)
    ax2.set_xticks(xc)
    ax2.set_xticklabels(c_labels, fontsize=9.5)
    ax2.set_ylim(0, 92)
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    ax2.legend(fontsize=9)

    plt.tight_layout()
    plt.savefig(os.path.join(FIG_DIR, "fig_v3_symmetry_and_collab.png"), dpi=300)
    plt.close(fig)

    # 图 4：V4 小户数台区与全量 15+3 台区动态置信带覆盖率提升对照
    fig, ax = plt.subplots(figsize=(12.5, 4.8), dpi=300)
    cn_tbl = results["V4_dynamic_confidence_band"]["china_15_areas"]["by_area"]
    op_tbl = results["V4_dynamic_confidence_band"]["opsd_3_areas"]["by_area"]
    area_names = sorted(cn_tbl.keys()) + [f"OPSD_{k}" for k in sorted(op_tbl.keys())]
    static_c = [cn_tbl[k]["static_loao_cov_pct"] for k in sorted(cn_tbl.keys())] + \
               [op_tbl[k]["static_loao_cov_pct"] for k in sorted(op_tbl.keys())]
    cold_c = [cn_tbl[k]["dyn_cold_cov_pct"] for k in sorted(cn_tbl.keys())] + \
             [op_tbl[k]["dyn_cold_cov_pct"] for k in sorted(op_tbl.keys())]
    self_c = [cn_tbl[k]["dyn_self_te_cov_pct"] for k in sorted(cn_tbl.keys())] + \
             [op_tbl[k]["dyn_self_te_cov_pct"] for k in sorted(op_tbl.keys())]

    xa = np.arange(len(area_names))
    bw = 0.27
    ax.bar(xa - bw, static_c, bw, label="原静态 LOAO 跨台区经验带", color="#E53E3E", alpha=0.85)
    ax.bar(xa, cold_c, bw, label="新方案：冷启动边界感知动态带（零本区历史）", color="#3182CE")
    ax.bar(xa + bw, self_c, bw, label="新方案：自标定融合动态带（严格后半期留出）", color="#2F855A")
    ax.axhline(95.0, color="#1A202C", linestyle="--", linewidth=1.3, label="95% 目标覆盖红线")
    # 动态按台区名查找关键小户数薄弱台区位置，避免更换底库时硬编码下标越界或错位
    for target_prefix, label_m in [("T007", "T007(2户)"), ("OPSD_T02", "OPSD_T02(3表)")]:
        matched_indices = [idx for idx, nm in enumerate(area_names) if str(nm).startswith(target_prefix)]
        if not matched_indices:
            continue
        idx_mark = matched_indices[0]
        ax.annotate(f"{label_m}\n{static_c[idx_mark]:.1f}%→{cold_c[idx_mark]:.1f}%",
                    xy=(idx_mark, cold_c[idx_mark]), xytext=(idx_mark, 58),
                    ha="center", fontsize=8.5, fontweight="bold", color="#1A365D",
                    arrowprops=dict(arrowstyle="->", color="#1A365D", lw=1.1),
                    bbox=dict(boxstyle="round,pad=0.25", fc="#EBF8FF", ec="#3182CE"))
    ax.set_title("中德 18 个台区静态经验带 vs 台区画像驱动边界感知动态置信带覆盖率对比 (60 min, λ=5%)", fontsize=11, fontweight="bold", pad=28)
    ax.set_ylabel("样本外覆盖率 (%)", fontsize=10)
    ax.set_xticks(xa)
    ax.set_xticklabels(area_names, rotation=32, ha="right", fontsize=8.8)
    ax.set_ylim(50, 105)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.11), fontsize=8.8, ncol=4, frameon=False)

    plt.tight_layout()
    plt.savefig(os.path.join(FIG_DIR, "fig_v4_dynamic_confidence_band.png"), dpi=300)
    plt.close(fig)


def main():
    t0 = time.time()
    cn_npz = os.path.join(CACHE_DIR, "china_ext.npz")
    opsd_csv = os.path.join(CACHE_DIR, "OPSD_household_data_15min.csv")
    missing = [p for p in (cn_npz, opsd_csv) if not os.path.exists(p)]
    if missing:
        print("[提示] 未检测到离线大体积原始数据缓存文件（已在 .gitignore 中排除）：")
        for mp in missing:
            print(f"  - {mp}")
        print("仓库已内置预计算的 01_verification/verification_results.json 与 02_prototype/app/demo_dataset.json，平台与全部单元测试可直接运行；如需重跑全量原始验证，请将 data_cache/ 拷入项目根目录。")
        return
    print("[1/5] Loading China 15-area cache (china_ext.npz)...")
    d = np.load(cn_npz, allow_pickle=True)
    EXT = d["EXT"]
    areas = d["area"]
    dates = d["date"]
    labels = d["label"]

    Ppos = np.maximum(EXT, 0.0)
    Eref_pos = reference_energy_15min(Ppos)
    valid = Eref_pos >= 1.0

    Ppos_v = Ppos[valid]
    Eref_v = Eref_pos[valid]
    areas_v = areas[valid]
    dates_v = dates[valid]
    labels_v = labels[valid]

    is_holdout = dates_v >= SPLIT_DATE_CN
    is_ord = labels_v == 0
    is_pro = labels_v == 1

    print(f"    Valid China pos household-days: {len(Eref_v):,} (ord={is_ord.sum():,}, pro={is_pro.sum():,})")
    print(f"    Holdout (>={SPLIT_DATE_CN}): {is_holdout.sum():,} (ord={(is_holdout & is_ord).sum():,}, pro={(is_holdout & is_pro).sum():,})")

    print("[2/5] Loading German OPSD 9-meter full dataset...")
    opsd = load_opsd_records()
    Eref_opsd_15 = reference_energy_15min(opsd["EXT"])
    print(f"    Valid OPSD meter-days (full, no extra impute): {len(opsd['Ereg']):,}")

    print("[3/5] Running V1: Reporting Modes Comparison (Mode A / B / C vs Original E8)...")
    v1 = {
        "china_all_counts": {
            "total_valid": int(len(Eref_v)),
            "ordinary": int(is_ord.sum()),
            "prosumer": int(is_pro.sum()),
            "holdout_ordinary": int((is_holdout & is_ord).sum()),
            "holdout_prosumer": int((is_holdout & is_pro).sum()),
        },
        "orig_e8_baseline_delta2": {
            "note": "直接引自原研究报告表 6-3 时间留出冻结回放实算结果",
            "china_holdout_ordinary": {"net_point_saving_pct": 24.9, "coarse_trigger_rate_pct": 34.63, "online_p95_pct": 0.887},
            "china_holdout_prosumer": {"net_point_saving_pct": 4.8, "coarse_trigger_rate_pct": 81.63, "online_p95_pct": 0.298},
            "opsd_holdout_main": {"net_point_saving_pct": 60.3, "trigger_rate_pct": 23.8, "online_int_p95_pct": 1.003, "online_tot_p95_pct": 1.139},
            "opsd_holdout_full": {"net_point_saving_pct": 60.6, "trigger_rate_pct": 19.9, "online_int_p95_pct": 1.498, "online_tot_p95_pct": 2.573},
        },
        "china_holdout_delta2": {},
        "china_holdout_delta1": {},
        "opsd_full_delta2": {},
        "opsd_full_delta1": {},
    }

    for gname, mask in [("ordinary", is_holdout & is_ord), ("prosumer", is_holdout & is_pro), ("all", is_holdout)]:
        P_sub = Ppos_v[mask]
        E_sub = Eref_v[mask]
        v1["china_holdout_delta2"][gname] = {
            "n": int(mask.sum()),
            "mode_a_60": eval_mode_a(P_sub, E_sub, 4, 2.0),
            "mode_a_120": eval_mode_a(P_sub, E_sub, 8, 2.0),
            "mode_a_240": eval_mode_a(P_sub, E_sub, 16, 2.0),
            "mode_b_60": eval_mode_b(P_sub, E_sub, 4),
            "mode_b_120": eval_mode_b(P_sub, E_sub, 8),
            "mode_b_240": eval_mode_b(P_sub, E_sub, 16),
            "mode_c_60_15": eval_mode_c(P_sub, E_sub, 4),
            "mode_c_120_15": eval_mode_c(P_sub, E_sub, 8),
        }
        v1["china_holdout_delta1"][gname] = {
            "n": int(mask.sum()),
            "mode_a_60": eval_mode_a(P_sub, E_sub, 4, 1.0),
            "mode_a_120": eval_mode_a(P_sub, E_sub, 8, 1.0),
        }

    v1["opsd_full_delta2"] = {
        "n": int(len(opsd["Ereg"])),
        "mode_a_60": eval_mode_a(opsd["EXT"], Eref_opsd_15, 4, 2.0, opsd["Ereg"]),
        "mode_a_120": eval_mode_a(opsd["EXT"], Eref_opsd_15, 8, 2.0, opsd["Ereg"]),
        "mode_a_240": eval_mode_a(opsd["EXT"], Eref_opsd_15, 16, 2.0, opsd["Ereg"]),
        "mode_b_60": eval_mode_b(opsd["EXT"], Eref_opsd_15, 4, opsd["Ereg"]),
        "mode_b_120": eval_mode_b(opsd["EXT"], Eref_opsd_15, 8, opsd["Ereg"]),
        "mode_b_240": eval_mode_b(opsd["EXT"], Eref_opsd_15, 16, opsd["Ereg"]),
        "mode_c_60_15": eval_mode_c(opsd["EXT"], Eref_opsd_15, 4, opsd["Ereg"]),
        "mode_c_120_15": eval_mode_c(opsd["EXT"], Eref_opsd_15, 8, opsd["Ereg"]),
    }
    v1["opsd_full_delta1"] = {
        "n": int(len(opsd["Ereg"])),
        "mode_a_60": eval_mode_a(opsd["EXT"], Eref_opsd_15, 4, 1.0, opsd["Ereg"]),
        "mode_a_120": eval_mode_a(opsd["EXT"], Eref_opsd_15, 8, 1.0, opsd["Ereg"]),
    }

    print("[4/5] Running V2 (Telescoping & Anomaly Triage), V3 (Area Collab & Symmetry), V4 (Dynamic Band)...")
    tele_res, triage_res, area_series_cn = run_v2_telescoping_and_triage(areas_v, dates_v, Ppos_v, Eref_v)
    collab_res, sym_contract = run_v3_area_collab_and_symmetry(areas_v, dates_v, Ppos_v, Eref_v)
    v4_res = run_v4_dynamic_confidence_band(area_series_cn, opsd)

    results = {
        "meta": {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "runtime_sec": round(time.time() - t0, 2),
            "china_split_date": SPLIT_DATE_CN,
            "note": "注：如原复现说明指出，china_ext.npz 筛出普通用户 60,571 户-日（研究报告排版表为 60,518，差 0.09% 属缓存版本轻微漂移，P50/P95 差异 <0.01 pp）。"
        },
        "V1_reporting_modes": v1,
        "V2_telescoping_and_triage": {
            "telescoping_decay": tele_res,
            "anomaly_triage_1000trials": triage_res,
        },
        "V3_area_collab_and_symmetry": {
            "area_collab_topk_60min": collab_res,
            "symmetry_contract_lambda5": sym_contract,
        },
        "V4_dynamic_confidence_band": v4_res,
    }

    out_json = os.path.join(OUT_DIR, "verification_results.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print("[5/5] Generating publication-grade verification figures...")
    make_figures(results)

    # 输出可读 Markdown 摘要
    md_lines = [
        "# 技术解决方案四大核心策略实测对比验证报告（V1–V4）",
        "",
        f"- **实算耗时**：{results['meta']['runtime_sec']} s",
        f"- **中国底库**：15 台区有效受电 {v1['china_all_counts']['total_valid']:,} 户-日（后半期留出 ≥ {SPLIT_DATE_CN}：普通 {v1['china_all_counts']['holdout_ordinary']:,}、产消 {v1['china_all_counts']['holdout_prosumer']:,}）",
        f"- **德国底库**：OPSD 9 块实测电表完整表（不另插补）{v1['opsd_full_delta2']['n']:,} 表-日（寄存器日差参考）",
        "",
        "## V1：降频策略全景对比（δ = 2% 严格留出期）",
        "",
        "| 策略方案 | 用户群 | 触发补发率 | 误触发率 | 名义点数净省率 | DL/T 698.45 字节净省 (18B/85B) | 在线间隔 P95 / P100 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        "| 原研究 E8（全天盲触发） | 中国普通用户 | 34.63% (粗档) | 高 (日间误回退) | 24.9% | — | 0.887% / >2% |",
        "| 原研究 E8（全天盲触发） | 中国产消者 | 81.63% (粗档) | 极高 (云遮误回退) | 4.8% | — | 0.298% / >2% |",
    ]
    for grp_lbl, grp_k in [("中国普通用户", "ordinary"), ("中国产消者", "prosumer")]:
        g = v1["china_holdout_delta2"][grp_k]
        for m_lbl, m_k in [("Mode A-60 (式10b闭环)", "mode_a_60"), ("Mode A-120 (式10b闭环)", "mode_a_120")]:
            r = g[m_k]
            md_lines.append(
                f"| {m_lbl} | {grp_lbl} | {r['trigger_rate_pct']}% | {r['false_trigger_rate_pct']}% | "
                f"**{r['net_point_saving_pct']}%** | {r['byte_saving_power_18B_pct']}% / {r['byte_saving_full_85B_pct']}% | "
                f"{r['online_int_p95_pct']}% / {r['online_int_p100_pct']}% |"
            )
        rb = g["mode_b_120"]
        md_lines.append(
            f"| Mode B-120 (零点+6B配平) | {grp_lbl} | 0.0% | 0.0% | "
            f"**{rb['net_point_saving_incl_scalar_pct']}%** | {rb['byte_saving_power_18B_pct']}% / {rb['byte_saving_full_85B_pct']}% | "
            f"0% / {rb['online_int_max_pct']}% |"
        )
        rc = g["mode_c_120_15"]
        md_lines.append(
            f"| Mode C-120/15 (零滞后变步长) | {grp_lbl} | 0.0% | 0.0% | "
            f"**{rc['net_point_saving_pct']}%** | {rc['byte_saving_power_18B_pct']}% / {rc['byte_saving_full_85B_pct']}% | "
            f"0% / {rc['online_int_max_pct']}% |"
        )

    md_lines += [
        "",
        "## V2：跨日 Telescoping 严格抵消与真/假线损异常二级分流",
        "",
        f"- **60 min 中心窗累计误差 P95 衰减**：1 日 `{tele_res['60']['1d']['p95_pct']}%` → 3 日 `{tele_res['60']['3d']['p95_pct']}%` → 7 日 `{tele_res['60']['7d']['p95_pct']}%` → 30 日 `{tele_res['60']['30d']['p95_pct']}%`（衰减至 1 日的 `{tele_res['60']['30d']['decay_vs_1d_p95']*100:.2f}%`）。",
        f"- **1,000 组真/假异常对照实测**：传统单日告警假异常误报率 **{triage_res['single_day_fpr_pct']}%**；升级二级分流器（动态带 + 3 日 Telescoping 校验）后误报率骤降至 **{triage_res['triage_2stage_fpr_pct']}%**（误报削减 **{triage_res['fpr_reduction_pct']}%**），同时真实持续窃电/高损检出率保持 **{triage_res['triage_2stage_tpr_pct']}%**。",
        "",
        "## V3：边端聚合级协同补点与四维对称契约",
        "",
        f"- **四维对称契约（λ=5%, 60 min）**：非对称（售左矩配供梯形）线损偏差 P95 高达 `{sym_contract['asym_left_vs_trapz']['dlam_p95_pp']} pp`（R95 仅 `{sym_contract['asym_left_vs_trapz']['R95_pct']}%`）；边端强制对称梯形后压至 `{sym_contract['sym_trapz_both']['dlam_p95_pp']} pp`（R95 `{sym_contract['sym_trapz_both']['R95_pct']}%`）；升级 Mode B 零点单标量配平后压至 `{sym_contract['sym_mode_b_compensated']['dlam_p95_pp']} pp`（浮点零误差）。",
        f"- **台区聚合级 Top-K 协同补点（60 min 粗档）**：目标台区售电误差 ≤ 0.2% 时，仅需回采 **{collab_res['delta_0.2pct']['hh_backfill_rate_pct']}%** 户-日，全网名义点数净省 **{collab_res['delta_0.2pct']['net_point_saving_pct']}%**，台区误差最大值严格锁定 ≤ `{collab_res['delta_0.2pct']['area_max_after_pct']}%`；目标 ≤ 0.5% 时净省 **{collab_res['delta_0.5pct']['net_point_saving_pct']}%**。",
        "",
        "## V4：小户数台区自适应动态置信带（60 min, λ=5%）",
        "",
        f"- **中国 15 台区**：原静态 LOAO 总体覆盖 `{v4_res['china_15_areas']['summary']['overall_static_loao_cov_pct']}%`、最差小台区 T007 仅 `{v4_res['china_15_areas']['by_area']['T007']['static_loao_cov_pct']}%`；新方案冷启动动态带总体覆盖升至 **`{v4_res['china_15_areas']['summary']['overall_dyn_cold_cov_pct']}%`**，T007 跃升至 **`{v4_res['china_15_areas']['by_area']['T007']['dyn_cold_cov_pct']}%`**，自标定留出期覆盖 **`{v4_res['china_15_areas']['by_area']['T007']['dyn_self_te_cov_pct']}%`**。",
        f"- **德国 OPSD 3 台区**：原静态 LOAO 最差台区 T02 仅 `{v4_res['opsd_3_areas']['by_area']['T02']['static_loao_cov_pct']}%`；新方案冷启动动态带将 T02 跃升至 **`{v4_res['opsd_3_areas']['by_area']['T02']['dyn_cold_cov_pct']}%`**，自标定留出期达 **`{v4_res['opsd_3_areas']['by_area']['T02']['dyn_self_te_cov_pct']}%`**。",
    ]

    with open(os.path.join(OUT_DIR, "verification_summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")

    print("ALL VERIFICATIONS DONE in %.2fs!" % (time.time() - t0))
    print("\n".join(md_lines[:28]))


if __name__ == "__main__":
    main()
