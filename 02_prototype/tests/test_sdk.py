# -*- coding: utf-8 -*-
"""边端核心 SDK 单元测试 + 台区融合终端(TTU)资源性能基准测试"""

import os
import sys
import time
import unittest
import numpy as np

SDK_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "sdk"))
sys.path.insert(0, SDK_DIR)

from boundary_meter_sdk import (
    EXT_LEN,
    DAY_LO,
    DAY_HI,
    MeterDayRingBuffer,
    BoundaryAdaptiveEncoder,
    MasterReconstructor,
    FourDimSymmetryGateway,
    EdgeAreaCollaborator,
    DynamicConfidenceBandTriage,
    compute_boundary_scalars,
    reference_energy_15min,
)


class TestBoundaryMeterSDK(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(42)
        # 构造带强烈日界阶跃与午间光伏反送的测试曲线
        t = np.arange(-8, 105) * 0.25
        base = 1.8 + 1.2 * np.sin(2 * np.pi * t / 24.0) - 3.5 * np.exp(-0.5 * ((t - 12.5) / 2.2) ** 2)
        # 注入 00:00 日界阶跃跳变（含正向与反向跨零点跳变），制造显著日界不对称
        base[DAY_LO - 4 : DAY_LO] += 4.5
        base[DAY_HI - 2 : DAY_HI + 2] -= 3.8
        base += rng.normal(0.0, 0.2, size=EXT_LEN)
        self.p_net = base.astype(np.float32)
        self.p_pos = np.maximum(self.p_net.astype(np.float64), 0.0)
        self.p_neg = np.maximum(-self.p_net.astype(np.float64), 0.0)
        self.e_ref = reference_energy_15min(self.p_pos)
        self.e_ref_neg = reference_energy_15min(self.p_neg)
        self.enc = BoundaryAdaptiveEncoder()
        self.rec = MasterReconstructor()

    def test_level0_register_priority(self):
        buf = MeterDayRingBuffer("T001_U001", "2026-01-10", self.p_net, register_kwh_pos=25.678, register_kwh_neg=11.2)
        pkt = self.enc.encode(buf, mode="MODE_A", step_min=60, prefer_register=True)
        self.assertEqual(pkt.channel_level, "LEVEL_0_REGISTER")
        ep, en = self.rec.reconstruct(pkt)
        self.assertAlmostEqual(ep, 25.678, places=10)
        self.assertAlmostEqual(en, 11.2, places=10)

        # 验证 register_kwh_neg 为 NaN 或负数时必须拒绝走 Level 0 表码直通，安全降级至功率积分
        buf_bad_neg = MeterDayRingBuffer("T001_U001", "2026-01-10", self.p_net, register_kwh_pos=25.678, register_kwh_neg=float("nan"))
        self.assertFalse(buf_bad_neg.has_valid_register())
        pkt_fb = self.enc.encode(buf_bad_neg, mode="MODE_B", step_min=60, prefer_register=True)
        self.assertEqual(pkt_fb.channel_level, "LEVEL_1_MODE_B")

    def test_mode_a_exact_trigger_and_bound(self):
        buf = MeterDayRingBuffer("T001_U001", "2026-01-10", self.p_net)
        pkt = self.enc.encode(buf, mode="MODE_A", step_min=60, delta_pct=2.0, prefer_register=False)
        ep, en = self.rec.reconstruct(pkt)
        rel_err = abs(ep - self.e_ref) / self.e_ref * 100.0
        rel_err_neg = abs(en - self.e_ref_neg) / max(self.e_ref_neg, 1e-9) * 100.0
        self.assertLessEqual(rel_err, 2.0 + 1e-12)
        self.assertLessEqual(rel_err_neg, 2.0 + 1e-12)
        # 日界已注入大阶跃，验证必然精准触发并重算至正反向双通道零误差
        self.assertTrue(pkt.triggered_backfill)
        self.assertAlmostEqual(rel_err, 0.0, places=10)
        self.assertAlmostEqual(rel_err_neg, 0.0, places=10)

    def test_mode_b_zero_error_identity_all_steps(self):
        buf = MeterDayRingBuffer("T001_U001", "2026-01-10", self.p_net)
        for dtm in (30, 60, 120, 240):
            pkt = self.enc.encode(buf, mode="MODE_B", step_min=dtm, prefer_register=False)
            ep, en = self.rec.reconstruct(pkt)
            rel_err = abs(ep - self.e_ref) / self.e_ref * 100.0
            rel_err_neg = abs(en - self.e_ref_neg) / max(self.e_ref_neg, 1e-9) * 100.0
            self.assertLess(rel_err, 1e-11, f"Mode B pos failed zero-error identity at {dtm}min")
            self.assertLess(rel_err_neg, 1e-11, f"Mode B neg failed zero-error identity at {dtm}min")
            self.assertEqual(pkt.extra_scalar_bytes, 6)

    def test_mode_c_zero_lag_zero_error(self):
        buf = MeterDayRingBuffer("T001_U001", "2026-01-10", self.p_net)
        for dtm, exp_pts in ((60, 28), (120, 20)):
            pkt = self.enc.encode(buf, mode="MODE_C", step_min=dtm, prefer_register=False)
            ep, en = self.rec.reconstruct(pkt)
            rel_err = abs(ep - self.e_ref) / self.e_ref * 100.0
            rel_err_neg = abs(en - self.e_ref_neg) / max(self.e_ref_neg, 1e-9) * 100.0
            self.assertLess(rel_err, 1e-11)
            self.assertLess(rel_err_neg, 1e-11, f"Mode C neg failed zero-error identity at {dtm}min")
            self.assertEqual(pkt.points_transmitted, exp_pts)

    def test_missing_cross_day_safe_fallback(self):
        p_miss = self.p_net.copy()
        p_miss[0] = np.nan  # 240 min 跨日边界缺测
        buf = MeterDayRingBuffer("T001_U002", "2026-01-10", p_miss)
        pkt = self.enc.encode(buf, mode="MODE_B", step_min=240, prefer_register=False)
        self.assertEqual(pkt.channel_level, "LEVEL_1_FALLBACK_15MIN")
        self.assertEqual(pkt.step_min, 15)

    def test_four_dim_symmetry_gateway_interception(self):
        buf = MeterDayRingBuffer("T001_U001", "2026-01-10", self.p_net)
        p_sup = self.enc.encode(buf, mode="MODE_A", step_min=60, delta_pct=99.0, prefer_register=False)
        p_con = self.enc.encode(buf, mode="MODE_A", step_min=60, delta_pct=99.0, prefer_register=False)
        self.assertTrue(FourDimSymmetryGateway.validate_pair(p_sup, p_con).passed)

        # 注入非对称算子（售电左矩形）
        p_con.operator = "rect_left"
        res = FourDimSymmetryGateway.validate_pair(p_sup, p_con)
        self.assertFalse(res.passed)
        self.assertEqual(res.action_taken, "INTERCEPT_AND_FORCE_ALIGN_15MIN")

        # 注入相位偏移
        p_con.operator = "trapz"
        p_con.phase_offset_min = 15
        self.assertFalse(FourDimSymmetryGateway.validate_pair(p_sup, p_con).passed)

        # 注入第 3 维步长失配（Mode A 60min vs Mode A 120min 必须被拦截）
        p_con_120 = self.enc.encode(buf, mode="MODE_A", step_min=120, delta_pct=99.0, prefer_register=False)
        self.assertFalse(FourDimSymmetryGateway.validate_pair(p_sup, p_con_120).passed)

        # 验证总表 Level 0 冻结表码与户表 Mode B 零误差模式兼容放行
        buf_reg = MeterDayRingBuffer("T001_MAIN", "2026-01-10", self.p_net, register_kwh_pos=100.0)
        p_reg = self.enc.encode(buf_reg, mode="MODE_A", step_min=60, prefer_register=True)
        p_mb = self.enc.encode(buf, mode="MODE_B", step_min=120, prefer_register=False)
        self.assertTrue(FourDimSymmetryGateway.validate_pair(p_reg, p_mb).passed)

    def test_area_collab_topk(self):
        ids = [f"U{i:03d}" for i in range(40)]
        errs = np.array([0.8, -0.1, 0.7, 0.6] + [0.01, -0.01] * 18)
        res = EdgeAreaCollaborator.select_topk_backfill(ids, errs, total_area_energy_kwh=200.0, target_area_delta_pct=0.2)
        self.assertTrue(res["triggered"])
        self.assertLessEqual(res["area_rel_err_after_pct"], 0.2)
        self.assertEqual(res["k_selected"], 3)

    def test_triage_cross_day_false_alarm_vs_true_anomaly(self):
        triage = DynamicConfidenceBandTriage()
        # 假异常：第1日转移 -1.5 kWh 给第2日（总供电100 kWh，正常售电95 kWh，λ=5%）
        fake = triage.triage_area_day(
            lam_baseline_pct=5.0,
            supply_3d_kwh=[100.0, 100.0, 100.0],
            consumer_3d_kwh=[93.5, 96.5, 95.0],
            n_eff_households=40,
            eps_c_boundary_pct=0.2,
        )
        self.assertEqual(fake["status"], "CROSS_DAY_SHIFT_FALSE_ALARM")
        self.assertFalse(fake["dispatch_workorder"])

        # 真异常：连续 3 日窃电流失 1.5 kWh/日
        real = triage.triage_area_day(
            lam_baseline_pct=5.0,
            supply_3d_kwh=[100.0, 100.0, 100.0],
            consumer_3d_kwh=[93.5, 93.5, 93.5],
            n_eff_households=40,
            eps_c_boundary_pct=0.2,
        )
        self.assertEqual(real["status"], "CONFIRMED_TRUE_ANOMALY")
        self.assertTrue(real["dispatch_workorder"])


def run_benchmark():
    """模拟 200 户大型台区在 TTU 边端执行全流程（编码+校验+重建）的内存与时延基准。"""
    rng = np.random.default_rng(123)
    n_hh = 200
    bufs = [
        MeterDayRingBuffer(f"T001_U{i:03d}", "2026-01-10", rng.uniform(0.1, 4.0, size=EXT_LEN).astype(np.float32))
        for i in range(n_hh)
    ]
    enc = BoundaryAdaptiveEncoder()
    rec = MasterReconstructor()
    mem_per_hh = bufs[0].memory_bytes()

    t0 = time.perf_counter()
    for b in bufs:
        pkt = enc.encode(b, mode="MODE_B", step_min=120, prefer_register=False)
        rec.reconstruct(pkt)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    print(f"\n[TTU Edge Benchmark] 200-household area full Mode B encode+reconstruct: "
          f"total={elapsed_ms:.2f} ms ({elapsed_ms/n_hh:.3f} ms/household), "
          f"ring_buffer={mem_per_hh} B/household ({mem_per_hh*n_hh/1024:.1f} KB for 200 households, <0.01% of 1GB TTU RAM)")


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestBoundaryMeterSDK)
    runner = unittest.TextTestRunner(verbosity=2)
    res = runner.run(suite)
    run_benchmark()
    sys.exit(0 if res.wasSuccessful() else 1)
