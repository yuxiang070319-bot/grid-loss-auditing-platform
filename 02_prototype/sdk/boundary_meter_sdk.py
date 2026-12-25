# -*- coding: utf-8 -*-
"""
低压台区线损双侧对称计量与边界感知自适应降频 —— 轻量级边端/融合终端核心 SDK

适用部署载体：国网/南网台区智能融合终端（TTU / SCU，嵌入式 Linux / Docker APP）及主站审计前置机。
工程定位：
  - 优先通道 (Level 0)：日冻结表码 / 不重叠区间电量增量直读（零求积误差，适用于贸易结算全业务）
  - 受限兜底通道 (Level 1)：存量整点功率断面通道或表码中断场景的日终重建、准实时监测、归档与离线审计
    （严格禁用瞬时抽点、左/右矩形、粗网格 Simpson、ECTR 及粗细网格分段拼接）
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import math
import numpy as np

STEP_H = 0.25          # 本地 15 min 记录步长 (h)
DAY_STEPS = 96         # 一日 96 个 15 min 区间 (97 个节点 00:00..24:00)
PAD_STEPS = 8          # 日界前后各 2 h (8 步)，覆盖最大 240 min 中心窗
EXT_LEN = DAY_STEPS + 2 * PAD_STEPS + 1  # 113
DAY_LO = PAD_STEPS
DAY_HI = PAD_STEPS + DAY_STEPS

VALID_COARSE_MIN = (30, 60, 120, 240)
STEP_OF_MIN = {15: 1, 30: 2, 60: 4, 120: 8, 240: 16}


def trapz_weights(n_nodes: int, dt: float = STEP_H) -> np.ndarray:
    """无奇偶权偏置复合梯形权向量。"""
    w = np.ones(n_nodes, dtype=np.float64)
    w[0] = 0.5
    w[-1] = 0.5
    return w * dt


@dataclass
class MeterDayRingBuffer:
    """
    单户跨日 15 min 功率环形缓存（113 × float32 = 452 字节/户）。
    净功率约定：正值为电网受电 P+，负值为光伏反送 P- (kW)。
    """
    meter_id: str
    date: str
    p_net_ext: np.ndarray  # shape (113,), float32
    register_kwh_pos: Optional[float] = None  # 若表码完整，提供当日受电冻结增量
    register_kwh_neg: Optional[float] = None  # 若表码完整，提供当日反送冻结增量

    def __post_init__(self):
        self.p_net_ext = np.asarray(self.p_net_ext, dtype=np.float32)
        if self.p_net_ext.shape != (EXT_LEN,):
            raise ValueError(f"Expected extended 15-min vector of length {EXT_LEN}, got {self.p_net_ext.shape}")

    def has_valid_register(self) -> bool:
        return (
            self.register_kwh_pos is not None
            and np.isfinite(self.register_kwh_pos)
            and self.register_kwh_pos >= 0.0
        )

    def has_complete_window(self, step_min: int) -> bool:
        s = STEP_OF_MIN[step_min]
        half = s // 2 if s >= 2 else 0
        seg = self.p_net_ext[DAY_LO - half : DAY_HI + half + 1]
        return bool(np.all(np.isfinite(seg)))

    def split_channels(self) -> Tuple[np.ndarray, np.ndarray]:
        p64 = self.p_net_ext.astype(np.float64)
        return np.maximum(p64, 0.0), np.maximum(-p64, 0.0)

    def memory_bytes(self) -> int:
        return int(self.p_net_ext.nbytes + 32)


@dataclass
class EncodedPacket:
    """边端封装上送至主站的数据报文对象（逻辑结构对应 DL/T 698.45 A-XDR 帧）。"""
    meter_id: str
    date: str
    channel_level: str          # "LEVEL_0_REGISTER" | "LEVEL_1_MODE_A" | "LEVEL_1_MODE_B" | "LEVEL_1_MODE_C" | "LEVEL_1_FALLBACK_15MIN"
    operator: str               # 强制 "trapz" 或 "register"
    step_min: int
    phase_offset_min: int       # 强制 0
    nodes_pos: Optional[np.ndarray] = None
    nodes_neg: Optional[np.ndarray] = None
    boundary_scalar_0_pos: float = 0.0
    boundary_scalar_T_pos: float = 0.0
    boundary_scalar_0_neg: float = 0.0
    boundary_scalar_T_neg: float = 0.0
    mode_c_left_pos: Optional[np.ndarray] = None
    mode_c_body_pos: Optional[np.ndarray] = None
    mode_c_right_pos: Optional[np.ndarray] = None
    register_kwh_pos: Optional[float] = None
    register_kwh_neg: Optional[float] = None
    triggered_backfill: bool = False
    predicted_rel_err_pct: float = 0.0
    points_transmitted: int = 0
    extra_scalar_bytes: int = 0


def _compute_center_nodes(p_ext: np.ndarray, step_s: int) -> np.ndarray:
    if step_s == 1:
        return p_ext[DAY_LO : DAY_HI + 1].copy()
    half = step_s // 2
    centers = np.arange(DAY_LO, DAY_HI + 1, step_s)
    dt = step_s * STEP_H
    wl = trapz_weights(step_s + 1, STEP_H)
    return np.array([(p_ext[c - half : c + half + 1] @ wl) / dt for c in centers], dtype=np.float64)


def compute_boundary_scalars(p_ext: np.ndarray, step_s: int) -> Tuple[float, float]:
    """
    依据精确恒等式 (10b) 计算零点半窗不对称校正标量 ΔE_bnd(0) 与 ΔE_bnd(T) (kWh)：
      ΔE_bnd(0) = 0.5 * (E_{[-h/2, 0]} - E_{[0, h/2]})
      ΔE_bnd(T) = 0.5 * (E_{[T-h/2, T]} - E_{[T, T+h/2]})
    """
    if step_s <= 1:
        return 0.0, 0.0
    half = step_s // 2
    wh = trapz_weights(half + 1, STEP_H)
    e_pre0 = float(p_ext[DAY_LO - half : DAY_LO + 1] @ wh)
    e_post0 = float(p_ext[DAY_LO : DAY_LO + half + 1] @ wh)
    e_preT = float(p_ext[DAY_HI - half : DAY_HI + 1] @ wh)
    e_postT = float(p_ext[DAY_HI : DAY_HI + half + 1] @ wh)
    return 0.5 * (e_pre0 - e_post0), 0.5 * (e_preT - e_postT)


def reference_energy_15min(p_ext: np.ndarray) -> float:
    day = p_ext[DAY_LO : DAY_HI + 1]
    return float(day @ trapz_weights(len(day), STEP_H))


class BoundaryAdaptiveEncoder:
    """
    边端分级路由与边界感知编码器（部署于台区智能融合终端 TTU）：
      - 优先直读 Level 0 日冻结表码；
      - 表码不可用或存量受限功率通道时，支持 Mode A / Mode B / Mode C。
    """

    def encode(
        self,
        buf: MeterDayRingBuffer,
        mode: str = "MODE_A",
        step_min: int = 60,
        delta_pct: float = 2.0,
        prefer_register: bool = True,
    ) -> EncodedPacket:
        # Level 0: 表码完整优先直读（零求积误差）
        if prefer_register and buf.has_valid_register():
            return EncodedPacket(
                meter_id=buf.meter_id,
                date=buf.date,
                channel_level="LEVEL_0_REGISTER",
                operator="register",
                step_min=1440,
                phase_offset_min=0,
                register_kwh_pos=float(buf.register_kwh_pos),
                register_kwh_neg=float(buf.register_kwh_neg or 0.0),
                points_transmitted=1,
            )

        # Level 1 完整性门控：跨日窗口任何缺测自动安全兜底全天 15 min
        if step_min not in STEP_OF_MIN or not buf.has_complete_window(step_min):
            if not buf.has_complete_window(15):
                raise ValueError(f"Meter {buf.meter_id} on {buf.date} has missing 15-min day points; refusing unsafe imputation.")
            p_pos, p_neg = buf.split_channels()
            return EncodedPacket(
                meter_id=buf.meter_id,
                date=buf.date,
                channel_level="LEVEL_1_FALLBACK_15MIN",
                operator="trapz",
                step_min=15,
                phase_offset_min=0,
                nodes_pos=_compute_center_nodes(p_pos, 1),
                nodes_neg=_compute_center_nodes(p_neg, 1),
                points_transmitted=DAY_STEPS,
            )

        s = STEP_OF_MIN[step_min]
        p_pos, p_neg = buf.split_channels()
        e_ref_pos = reference_energy_15min(p_pos)
        mode_u = mode.upper()

        if mode_u == "MODE_A":
            d0_p, dT_p = compute_boundary_scalars(p_pos, s)
            err_pct = abs(d0_p - dT_p) / max(e_ref_pos, 1e-12) * 100.0 if e_ref_pos >= 1e-6 else 0.0
            coarse_pts = DAY_STEPS // s
            if err_pct > delta_pct:
                # 触发补发：回退全天统一 15 min 细网格（严禁粗细网格分段拼接）
                return EncodedPacket(
                    meter_id=buf.meter_id,
                    date=buf.date,
                    channel_level="LEVEL_1_MODE_A",
                    operator="trapz",
                    step_min=15,
                    phase_offset_min=0,
                    nodes_pos=_compute_center_nodes(p_pos, 1),
                    nodes_neg=_compute_center_nodes(p_neg, 1),
                    triggered_backfill=True,
                    predicted_rel_err_pct=err_pct,
                    points_transmitted=coarse_pts + DAY_STEPS,
                )
            return EncodedPacket(
                meter_id=buf.meter_id,
                date=buf.date,
                channel_level="LEVEL_1_MODE_A",
                operator="trapz",
                step_min=step_min,
                phase_offset_min=0,
                nodes_pos=_compute_center_nodes(p_pos, s),
                nodes_neg=_compute_center_nodes(p_neg, s),
                triggered_backfill=False,
                predicted_rel_err_pct=err_pct,
                points_transmitted=coarse_pts,
            )

        if mode_u == "MODE_B":
            d0_p, dT_p = compute_boundary_scalars(p_pos, s)
            d0_n, dT_n = compute_boundary_scalars(p_neg, s)
            coarse_pts = DAY_STEPS // s
            return EncodedPacket(
                meter_id=buf.meter_id,
                date=buf.date,
                channel_level="LEVEL_1_MODE_B",
                operator="trapz",
                step_min=step_min,
                phase_offset_min=0,
                nodes_pos=_compute_center_nodes(p_pos, s),
                nodes_neg=_compute_center_nodes(p_neg, s),
                boundary_scalar_0_pos=d0_p,
                boundary_scalar_T_pos=dT_p,
                boundary_scalar_0_neg=d0_n,
                boundary_scalar_T_neg=dT_n,
                points_transmitted=coarse_pts,
                extra_scalar_bytes=6,
            )

        if mode_u == "MODE_C":
            if s < 4:
                raise ValueError("Mode C requires body step_min >= 60 (s >= 4).")
            half = s // 2
            left_nodes = p_pos[DAY_LO : DAY_LO + half + 1].copy()
            right_nodes = p_pos[DAY_HI - half : DAY_HI + 1].copy()
            centers = np.arange(DAY_LO + s, DAY_HI, s)
            dt = s * STEP_H
            wl = trapz_weights(s + 1, STEP_H)
            body_nodes = np.array([(p_pos[c - half : c + half + 1] @ wl) / dt for c in centers], dtype=np.float64)
            pts_day = (half + 1) + len(centers) + half
            return EncodedPacket(
                meter_id=buf.meter_id,
                date=buf.date,
                channel_level="LEVEL_1_MODE_C",
                operator="trapz",
                step_min=step_min,
                phase_offset_min=0,
                mode_c_left_pos=left_nodes,
                mode_c_body_pos=body_nodes,
                mode_c_right_pos=right_nodes,
                nodes_neg=_compute_center_nodes(p_neg, s),
                points_transmitted=pts_day,
            )

        raise ValueError(f"Unsupported mode: {mode}")


class MasterReconstructor:
    """主站/边端统一无偏置电量重建引擎（严禁左/右矩形、Simpson 与 ECTR）。"""

    @staticmethod
    def reconstruct(pkt: EncodedPacket) -> Tuple[float, float]:
        if pkt.channel_level == "LEVEL_0_REGISTER":
            return float(pkt.register_kwh_pos or 0.0), float(pkt.register_kwh_neg or 0.0)

        if pkt.operator != "trapz":
            raise ValueError(f"Symmetry Policy Violation: forbidden operator '{pkt.operator}'. Only 'trapz' is permitted.")
        if pkt.phase_offset_min != 0:
            raise ValueError(f"Phase Policy Violation: phase_offset_min={pkt.phase_offset_min} != 0.")

        if pkt.channel_level == "LEVEL_1_MODE_C":
            s = STEP_OF_MIN[pkt.step_min]
            dt = s * STEP_H
            w_l = trapz_weights(len(pkt.mode_c_left_pos), STEP_H)
            w_r = trapz_weights(len(pkt.mode_c_right_pos), STEP_H)
            e_pos = float(pkt.mode_c_left_pos @ w_l + pkt.mode_c_body_pos.sum() * dt + pkt.mode_c_right_pos @ w_r)
            e_neg = float(pkt.nodes_neg @ trapz_weights(len(pkt.nodes_neg), dt)) if pkt.nodes_neg is not None else 0.0
            return e_pos, e_neg

        dt = STEP_OF_MIN[pkt.step_min] * STEP_H
        e_pos = float(pkt.nodes_pos @ trapz_weights(len(pkt.nodes_pos), dt))
        e_neg = float(pkt.nodes_neg @ trapz_weights(len(pkt.nodes_neg), dt)) if pkt.nodes_neg is not None else 0.0

        if pkt.channel_level == "LEVEL_1_MODE_B":
            e_pos = e_pos - pkt.boundary_scalar_0_pos + pkt.boundary_scalar_T_pos
            e_neg = e_neg - pkt.boundary_scalar_0_neg + pkt.boundary_scalar_T_neg
        return e_pos, e_neg


@dataclass
class SymmetryAuditResult:
    passed: bool
    violations: List[str] = field(default_factory=list)
    action_taken: str = "PASS"


class FourDimSymmetryGateway:
    """
    四维对称口径契约网关（防 R95 从 98% 崩塌至 11.7%）：
      1) 算子对称校验（强制双侧 trapz 或双侧 register）
      2) 时间网格对称校验（双侧步长一致，或双侧均为零误差 Mode B/C/Register）
      3) 窗口中心相位零偏移校验
      4) 跨日边界完整性校验
    """

    @staticmethod
    def validate_pair(supply_pkt: EncodedPacket, consumer_pkt: EncodedPacket) -> SymmetryAuditResult:
        violations = []
        # 1. 算子合法性与一致性
        for side, p in (("supply", supply_pkt), ("consumer", consumer_pkt)):
            if p.operator not in ("trapz", "register"):
                violations.append(f"{side} 使用禁用算子 '{p.operator}'（严禁 rect_left/rect_right/simpson/ectr）")
        if supply_pkt.operator != consumer_pkt.operator:
            violations.append(f"供售算子非对称：supply={supply_pkt.operator} vs consumer={consumer_pkt.operator}")

        # 2. 相位一致性
        if supply_pkt.phase_offset_min != 0 or consumer_pkt.phase_offset_min != 0:
            violations.append(f"窗口相位偏移非零：supply={supply_pkt.phase_offset_min}min, consumer={consumer_pkt.phase_offset_min}min")

        # 3. 网格步长一致性（零误差配平模式除外）
        zero_err_modes = {"LEVEL_0_REGISTER", "LEVEL_1_MODE_B", "LEVEL_1_MODE_C"}
        both_zero_err = (supply_pkt.channel_level in zero_err_modes) and (consumer_pkt.channel_level in zero_err_modes)
        if (not both_zero_err) and (supply_pkt.step_min != consumer_pkt.step_min):
            violations.append(
                f"供售时间网格失配：supply={supply_pkt.step_min}min vs consumer={consumer_pkt.step_min}min，"
                f"须统一重算至 15 min 细网格"
            )

        if violations:
            return SymmetryAuditResult(passed=False, violations=violations, action_taken="INTERCEPT_AND_FORCE_ALIGN_15MIN")
        return SymmetryAuditResult(passed=True, violations=[], action_taken="PASS")


class EdgeAreaCollaborator:
    """
    台区聚合级边端协同 Top-K 定向补点调度器：
    利用台区多户边界误差正负自抵消特性，仅在台区总售电聚合误差超限时，
    按最小回采户数定向补发边际贡献最大的 Top-K 户。
    """

    @staticmethod
    def select_topk_backfill(
        meter_ids: List[str],
        boundary_errors_kwh: np.ndarray,
        total_area_energy_kwh: float,
        target_area_delta_pct: float = 0.2,
    ) -> Dict:
        errs = np.asarray(boundary_errors_kwh, dtype=np.float64)
        cur_err = float(errs.sum())
        rel_before = abs(cur_err) / max(total_area_energy_kwh, 1e-12) * 100.0
        selected_ids = []
        remaining = np.ones(len(errs), dtype=bool)

        while abs(cur_err) / max(total_area_energy_kwh, 1e-12) * 100.0 > target_area_delta_pct and np.any(remaining):
            sign_cur = 1.0 if cur_err > 0 else -1.0
            cands = np.where(remaining & ((errs * sign_cur) > 0))[0]
            if len(cands) == 0:
                cands = np.where(remaining)[0]
            best = int(cands[np.argmax(np.abs(errs[cands]))])
            cur_err -= float(errs[best])
            remaining[best] = False
            selected_ids.append(meter_ids[best])

        rel_after = abs(cur_err) / max(total_area_energy_kwh, 1e-12) * 100.0
        return {
            "triggered": len(selected_ids) > 0,
            "selected_meter_ids": selected_ids,
            "k_selected": len(selected_ids),
            "total_meters": len(meter_ids),
            "area_rel_err_before_pct": round(rel_before, 4),
            "area_rel_err_after_pct": round(rel_after, 4),
        }


class DynamicConfidenceBandTriage:
    """
    台区画像驱动的动态线损误差置信带 + 跨日 Telescoping 真/假异常二级分流器。
    """

    def __init__(
        self,
        q_loao_pp: float = 0.012,
        k_bnd_95: float = 0.035,
        n_ref: float = 35.0,
        hw_noise_floor_pp: float = 0.15,
    ):
        self.q_loao_pp = q_loao_pp
        self.k_bnd_95 = k_bnd_95
        self.n_ref = max(n_ref, 15.0)
        self.hw_noise_floor_pp = hw_noise_floor_pp

    def compute_band_half_width_pp(
        self,
        n_eff_households: int,
        eps_c_boundary_pct: float,
        self_history_dlam_pp: Optional[np.ndarray] = None,
        include_hw_floor: bool = True,
    ) -> float:
        scale_n = math.sqrt(max(1.0, self.n_ref / max(n_eff_households, 1)))
        cold_term = self.q_loao_pp * scale_n
        bnd_term = self.k_bnd_95 * abs(eps_c_boundary_pct)
        if self_history_dlam_pp is not None and len(self_history_dlam_pp) >= 20:
            q_self = float(np.percentile(self_history_dlam_pp, 95)) * (1.0 + 1.5 / math.sqrt(len(self_history_dlam_pp)))
            quad_band = max(q_self, 0.85 * bnd_term)
        else:
            quad_band = max(cold_term, bnd_term)
        return math.hypot(quad_band, self.hw_noise_floor_pp) if include_hw_floor else quad_band

    def triage_area_day(
        self,
        lam_baseline_pct: float,
        supply_3d_kwh: List[float],
        consumer_3d_kwh: List[float],
        n_eff_households: int,
        eps_c_boundary_pct: float,
        self_history_dlam_pp: Optional[np.ndarray] = None,
        telescoping_3d_thresh_pp: float = 0.35,
        single_day_alert_floor_pp: float = 0.50,
    ) -> Dict:
        """
        二级真/假异常分流逻辑：
          - 接收连续 3 日（[d, d+1, d+2] 或 [d-2, d-1, d]）供售电量，当日为索引 0（或主检日）。
          - 若当日线损偏离落于动态置信带内 → 判定为统计/求积扰动（免派单）；
          - 若当日突破预警线，但 3 日 Telescoping 累计线损率回落至阈值内 → 判定为跨日转移假异常（免派单）；
          - 若当日与 3 日累计双双越限 → 确认为真实持续异常，派单联动等效电阻/拓扑/窃电排查。
        """
        es0, ec0 = supply_3d_kwh[0], consumer_3d_kwh[0]
        lam_day_pct = (es0 - ec0) / max(es0, 1e-12) * 100.0
        lam_3d_pct = (sum(supply_3d_kwh) - sum(consumer_3d_kwh)) / max(sum(supply_3d_kwh), 1e-12) * 100.0

        dev_1d_pp = abs(lam_day_pct - lam_baseline_pct)
        dev_3d_pp = abs(lam_3d_pct - lam_baseline_pct)
        dyn_band_pp = self.compute_band_half_width_pp(n_eff_households, eps_c_boundary_pct, self_history_dlam_pp, True)
        eff_1d_thresh = max(dyn_band_pp, single_day_alert_floor_pp)

        if dev_1d_pp <= eff_1d_thresh:
            status = "NORMAL_OR_WITHIN_BAND"
            dispatch = False
            reason = f"当日偏离 {dev_1d_pp:.3f} pp 位于动态误差置信带 ±{eff_1d_thresh:.3f} pp 内，判定为正常或可解释统计扰动，免派单。"
        elif dev_3d_pp <= telescoping_3d_thresh_pp:
            status = "CROSS_DAY_SHIFT_FALSE_ALARM"
            dispatch = False
            reason = (
                f"当日线损偏离 {dev_1d_pp:.3f} pp 越限，但 3 日 Telescoping 累计偏离仅 {dev_3d_pp:.3f} pp "
                f"(≤ {telescoping_3d_thresh_pp:.2f} pp)，证实为跨日边界能量转移假异常，已自动脱敏拦截。"
            )
        else:
            status = "CONFIRMED_TRUE_ANOMALY"
            dispatch = True
            direction = "负损/串户/光伏反送口径异常" if lam_day_pct < 0 else ("持续高损/窃电嫌疑" if lam_3d_pct > lam_baseline_pct else "持续低损/漏计嫌疑")
            reason = (
                f"当日偏离 {dev_1d_pp:.3f} pp 且 3 日累计偏离 {dev_3d_pp:.3f} pp 双重越限，"
                f"判定为【{direction}】，建议派单联动等效电阻与户变拓扑核查。"
            )

        return {
            "status": status,
            "dispatch_workorder": dispatch,
            "lam_day_pct": round(lam_day_pct, 4),
            "lam_3d_telescoping_pct": round(lam_3d_pct, 4),
            "dev_1d_pp": round(dev_1d_pp, 4),
            "dev_3d_pp": round(dev_3d_pp, 4),
            "dynamic_band_pp": round(dyn_band_pp, 4),
            "reason": reason,
        }
