# -*- coding: utf-8 -*-
"""从 china_ext.npz 中抽取真实典型用户日曲线与真实台区连续5日聚合序列，供 MVP 审计平台离线实时仿真。"""

import os
import json
import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CACHE = os.path.join(ROOT, "data_cache", "china_ext.npz")
OUT = os.path.join(ROOT, "02_prototype", "app", "demo_dataset.json")

import sys
sys.path.insert(0, os.path.join(ROOT, "02_prototype", "sdk"))
from boundary_meter_sdk import (
    DAY_LO, DAY_HI, STEP_H, trapz_weights,
    compute_boundary_scalars, reference_energy_15min,
)


def main():
    if not os.path.exists(CACHE):
        if os.path.exists(OUT):
            print(f"[提示] 原始大缓存 {CACHE} 不在当前环境，已直接复用现有内置抽样底库：{OUT}")
            return
        raise FileNotFoundError(f"未找到原始缓存 {CACHE} 且无现成 {OUT}，请先放置 data_cache/china_ext.npz。")
    d = np.load(CACHE, allow_pickle=True)
    EXT = d["EXT"]
    areas = d["area"]
    users = d["user"]
    dates = d["date"]
    labels = d["label"]

    Ppos = np.maximum(EXT.astype(np.float64), 0.0)
    Pneg = np.maximum(-EXT.astype(np.float64), 0.0)
    w97 = trapz_weights(97, STEP_H)
    Epos = Ppos[:, DAY_LO:DAY_HI + 1] @ w97
    Eneg = Pneg[:, DAY_LO:DAY_HI + 1] @ w97

    # 挑选 6 条极具代表性的真实户-日曲线
    sample_meters = []

    def add_sample(tag, desc, idx):
        p = EXT[idx].astype(np.float64)
        ep = float(Epos[idx])
        en = float(Eneg[idx])
        day_p = np.maximum(p[DAY_LO:DAY_HI + 1], 0.0)
        cv = float(day_p.std() / max(day_p.mean(), 1e-9))
        d0, dT = compute_boundary_scalars(np.maximum(p, 0.0), 4)
        err60 = abs(d0 - dT) / max(ep, 1e-9) * 100.0
        sample_meters.append({
            "id": f"{users[idx]}_{dates[idx]}",
            "tag": tag,
            "desc": desc,
            "area": str(areas[idx]),
            "user": str(users[idx]),
            "date": str(dates[idx]),
            "user_type": "光伏产消者" if int(labels[idx]) == 1 else "普通居民用户",
            "eref_pos_kwh": round(ep, 3),
            "eref_neg_kwh": round(en, 3),
            "cv": round(cv, 3),
            "err60_trapz_pct": round(err60, 4),
            "p_net_ext": [round(float(v), 4) for v in p],
        })

    # 1. 高波动光伏产消者（午间强烈反送但日界平稳 → 原E8会误触发，Mode A 零误差放行！）
    cand1 = np.where((labels == 1) & (Epos >= 5.0) & (Epos <= 15.0) & (Eneg >= 20.0))[0]
    best1 = None
    for idx in cand1[:5000]:
        d0, dT = compute_boundary_scalars(Ppos[idx], 4)
        err = abs(d0 - dT) / Epos[idx] * 100.0
        if err < 0.05:
            best1 = idx
            break
    add_sample("高光伏产消者（日界平稳型）", "午间强烈光伏反送、全天CV高，但日界半窗平稳：原E8误回退，Mode A 零误差放行", int(best1 if best1 is not None else cand1[0]))

    # 2. 高波动光伏产消者（日界突发型 → 60min 误差 > 3%，Mode A 精准拦截，Mode B 单标量归零）
    best2 = None
    for idx in cand1[:8000]:
        d0, dT = compute_boundary_scalars(Ppos[idx], 4)
        err = abs(d0 - dT) / Epos[idx] * 100.0
        if 3.0 <= err <= 7.0:
            best2 = idx
            break
    add_sample("高光伏产消者（日界阶跃型）", "00:00/24:00 附近大功率负荷阶跃启停导致60min误差超3%，验证Mode A精准拦截与Mode B零误差配平", int(best2 if best2 is not None else cand1[1]))

    # 3. 普通居民用户（早晚尖峰但日界平稳型）
    cand3 = np.where((labels == 0) & (Epos >= 6.0) & (Epos <= 18.0))[0]
    best3 = None
    for idx in cand3[:5000]:
        d0, dT = compute_boundary_scalars(Ppos[idx], 4)
        err = abs(d0 - dT) / Epos[idx] * 100.0
        if 0.15 <= err <= 0.6:
            best3 = idx
            break
    add_sample("普通居民用户（典型日尖峰型）", "白天早晚尖峰显著但日界变化平缓，内部守恒区完美消化日间尖峰", int(best3 if best3 is not None else cand3[0]))

    # 4. 普通居民用户（夜间零点充电/取暖突变型 → 60min 误差 > 3.5%）
    best4 = None
    for idx in cand3[:10000]:
        d0, dT = compute_boundary_scalars(Ppos[idx], 4)
        err = abs(d0 - dT) / Epos[idx] * 100.0
        if 3.5 <= err <= 8.0:
            best4 = idx
            break
    add_sample("普通居民用户（跨日阶跃超限型）", "零点跨日大功率启停引发显著半窗不对称，验证式(10b)精确残差感知", int(best4 if best4 is not None else cand3[1]))

    # 5. 大规模普通居民用户（高用电量）
    cand5 = np.where((labels == 0) & (Epos >= 35.0) & (Epos <= 80.0))[0]
    add_sample("普通居民大负荷户", "日受电超35 kWh 的典型多电器/电采暖居民用户", int(cand5[0]))

    # 6. T007 极小台区用户
    cand6 = np.where((areas == "T007") & (Epos >= 3.0))[0]
    add_sample("T007 极小户数台区样本户", "仅含2户有效受电的薄弱小台区样本，用于小台区脆弱性诊断", int(cand6[len(cand6)//2]))

    # 抽取 4 个典型真实台区的连续 5 日聚合数据（T002 纯产消大台区、T003 混合最大台区、T006 普通居民大台区、T007 2户极小台区）
    valid_mask = Epos >= 1.0
    df = pd.DataFrame({
        "area": areas[valid_mask],
        "date": dates[valid_mask],
        "idx": np.where(valid_mask)[0],
    })
    demo_areas = []
    area_desc_map = {
        "T002": ("纯产消者大型台区（127户）", 121, 99.45, 99.73),
        "T003": ("大规模混合台区（164户）", 67, 98.90, 99.73),
        "T006": ("普通居民为主中型台区（79户）", 41, 99.13, 100.0),
        "T007": ("极小户数薄弱台区（仅2户有效）", 2, 77.00, 100.0),
    }
    for a_code, (a_desc, med_nhh, loao_old, dyn_new) in area_desc_map.items():
        sub = df[df["area"] == a_code].groupby("date")["idx"].apply(list)
        ds = sorted(sub.index.tolist())
        # 找一段连续 5 日
        chosen_5 = None
        for i in range(len(ds) - 4):
            if (pd.Timestamp(ds[i + 4]) - pd.Timestamp(ds[i])).days == 4:
                # 尽量选户数接近中位数的日期段
                if len(sub[ds[i]]) >= max(1, med_nhh // 2):
                    chosen_5 = ds[i : i + 5]
                    break
        if chosen_5 is None:
            chosen_5 = ds[:5]
        days_list = []
        for dt_s in chosen_5:
            idxs = np.asarray(sub[dt_s])
            pc = Ppos[idxs].sum(axis=0)
            pn = Pneg[idxs].sum(axis=0)
            ec = float(Epos[idxs].sum())
            en = float(Eneg[idxs].sum())
            days_list.append({
                "date": dt_s,
                "n_hh": int(len(idxs)),
                "ec_ref_kwh": round(ec, 3),
                "en_ref_kwh": round(en, 3),
                "p_pos_ext": [round(float(v), 4) for v in pc],
            })
        demo_areas.append({
            "area": a_code,
            "desc": a_desc,
            "median_nhh": med_nhh,
            "static_loao_cov_pct": loao_old,
            "dyn_cold_cov_pct": dyn_new,
            "days_5": days_list,
        })

    payload = {
        "meta": {"source": "中国 Yan2026 15 台区真实 15 min 实测缓存抽样"},
        "sample_meters": sample_meters,
        "demo_areas": demo_areas,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    print(f"Saved demo dataset: {OUT} ({os.path.getsize(OUT)/1024:.1f} KB), {len(sample_meters)} meters, {len(demo_areas)} areas.")


if __name__ == "__main__":
    main()
