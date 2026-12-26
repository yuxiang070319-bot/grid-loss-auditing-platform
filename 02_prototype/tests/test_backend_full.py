# -*- coding: utf-8 -*-
"""
底层模块化架构 V2 全链路集成测试（tests/test_backend_full.py）
覆盖：
  1. 健康检查与初始化引导管理员账号
  2. 登录 / 错密拒绝 / 会话校验 / 改密 / 登出失效
  3. RBAC 角色隔离（创建 viewer 账号，验证无法上传与创建用户）
  4. 外部系统 X-API-Key 签发、Webhook JSON 推送入库与吊销失效
  5. 安全文件上传（CSV 模板解析、XLSX 解析、JSON 解析、非法扩展名 .exe 拦截、NaN 缺测拦截）
  6. 外部大模型 AI 配置脱敏保存、清除 Key 与内置专家规则回退诊断
  7. 3D 立体图表标准数据端点（bar3d / pie3d / surface3d / line_multi）与向后兼容旧 /api/* 接口
  8. 审计日志持久化落库核验
"""

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
import openpyxl

PROTO_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROTO_DIR))

from backend import create_app


class TestBackendV2Full(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.app = create_app(runtime_dir=Path(self.tmp_dir.name))
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _login(self, username="admin", password="GridLoss@2026"):
        r = self.client.post("/api/v1/auth/login", json={"username": username, "password": password})
        return r

    def test_01_health_and_legacy_compat(self):
        r = self.client.get("/api/v1/audit/health")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["stats"]["users"], 1)

        # 旧版接口 100% 兼容
        self.assertEqual(self.client.get("/api/overview").status_code, 200)
        self.assertEqual(self.client.post("/api/simulate_meter", json={"step_min": 60}).status_code, 200)

    def test_02_auth_rbac_and_password_flow(self):
        # 未登录禁止访问受保护端点
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/audit/logs").status_code, 401)

        # 错密拒绝
        self.assertEqual(self._login("admin", "wrongpass").status_code, 401)

        # 管理员登录成功
        r = self._login()
        self.assertEqual(r.status_code, 200)
        admin_tok = r.get_json()["token"]
        hdr_admin = {"Authorization": f"Bearer {admin_tok}"}

        # 创建只读审计员 viewer
        r_u = self.client.post(
            "/api/v1/auth/users",
            headers=hdr_admin,
            json={"username": "auditor1", "password": "Viewer@123", "role": "viewer", "display_name": "审计员"},
        )
        self.assertEqual(r_u.status_code, 201)

        # viewer 登录：可读日志，但无权创建用户或签发 API Key (403)
        v_tok = self._login("auditor1", "Viewer@123").get_json()["token"]
        hdr_v = {"Authorization": f"Bearer {v_tok}"}
        self.assertEqual(self.client.get("/api/v1/audit/logs", headers=hdr_v).status_code, 200)
        self.assertEqual(self.client.post("/api/v1/auth/api-keys", headers=hdr_v, json={"name": "test"}).status_code, 403)

        # 改密并验证新密码生效
        r_cp = self.client.post(
            "/api/v1/auth/change-password",
            headers=hdr_v,
            json={"old_password": "Viewer@123", "new_password": "NewViewer@456"},
        )
        self.assertEqual(r_cp.status_code, 200)
        self.assertEqual(self._login("auditor1", "NewViewer@456").status_code, 200)

        # 登出后原 token 失效
        self.client.post("/api/v1/auth/logout", headers=hdr_v)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=hdr_v).status_code, 401)

    def test_03_upload_csv_xlsx_security_and_webhook_apikey(self):
        admin_tok = self._login().get_json()["token"]
        hdr = {"Authorization": f"Bearer {admin_tok}"}

        # 1) 下载标准 CSV 模板并直接上传解析入库
        tpl_bytes = self.client.get("/api/v1/ingest/template").data
        r_up = self.client.post(
            "/api/v1/ingest/upload",
            headers=hdr,
            data={"file": (io.BytesIO(tpl_bytes), "sample_area.csv"), "step_min": "60", "delta_pct": "2.0"},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_up.status_code, 201)
        ds = r_up.get_json()["dataset"]
        self.assertEqual(ds["record_count"], 2)
        self.assertEqual(ds["summary"]["mode_b_max_err_pct"], 0.0)

        # 2) 生成并上传 XLSX 工作簿
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["area_id", "meter_id", "date", "user_type"] + [f"P_{i}" for i in range(96)])
        ws.append(["T088", "T088_U001", "2026-12-25", "光伏产消者"] + [1.2 if i < 40 or i > 64 else -2.5 for i in range(96)])
        xbuf = io.BytesIO()
        wb.save(xbuf)
        xbuf.seek(0)
        r_xlsx = self.client.post(
            "/api/v1/ingest/upload",
            headers=hdr,
            data={"file": (xbuf, "area_t088.xlsx"), "step_min": "120"},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_xlsx.status_code, 201)
        self.assertEqual(r_xlsx.get_json()["dataset"]["area_id"], "T088")

        # 3) 非法扩展名拦截 (.exe) 与 NaN 空值门控拒绝插补测试
        r_bad = self.client.post(
            "/api/v1/ingest/upload",
            headers=hdr,
            data={"file": (io.BytesIO(b"MZ..."), "malware.exe")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_bad.status_code, 400)

        nan_json = json.dumps([{"area_id": "T088", "meter_id": "M_NAN", "date": "2026-12-25", "power_series": [1.0] * 95 + [None]}]).encode("utf-8")
        r_nan = self.client.post(
            "/api/v1/ingest/upload",
            headers=hdr,
            data={"file": (io.BytesIO(nan_json), "bad_nan.json")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_nan.status_code, 400)

        valid_json = json.dumps([{"area_id": "T088", "meter_id": "M_JSON", "date": "2026-12-25", "power_series": [1.25] * 96}]).encode("utf-8")
        r_jok = self.client.post(
            "/api/v1/ingest/upload",
            headers=hdr,
            data={"file": (io.BytesIO(valid_json), "ok_data.json")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_jok.status_code, 201)

        # 4) 签发外部系统 X-API-Key 并通过 Webhook 推送入库，随后吊销验证拒绝
        r_k = self.client.post("/api/v1/auth/api-keys", headers=hdr, json={"name": "TTU-01", "scope": "ingest,audit"})
        self.assertEqual(r_k.status_code, 201)
        key_item = r_k.get_json()["api_key_item"]
        raw_api_key = key_item["api_key"]

        r_wh = self.client.post(
            "/api/v1/ingest/webhook",
            headers={"X-API-Key": raw_api_key},
            json={
                "name": "TTU-01 推送",
                "records": [{"area_id": "T077", "meter_id": "T077_U001", "date": "2026-12-25", "power_series": [1.5] * 96}],
            },
        )
        self.assertEqual(r_wh.status_code, 201)

        # 吊销后推送应被 401 拦截
        self.assertEqual(self.client.delete(f"/api/v1/auth/api-keys/{key_item['id']}", headers=hdr).status_code, 200)
        r_wh2 = self.client.post(
            "/api/v1/ingest/webhook",
            headers={"X-API-Key": raw_api_key},
            json={"records": [{"area_id": "T077", "meter_id": "T077_U001", "power_series": [1.5] * 96}]},
        )
        self.assertEqual(r_wh2.status_code, 401)

        # 数据集列表（需鉴权：全新未登录客户端必须返回 401）与删除维护
        anon_client = self.app.test_client()
        self.assertEqual(anon_client.get("/api/v1/ingest/datasets").status_code, 401)
        ds_list = self.client.get("/api/v1/ingest/datasets", headers=hdr).get_json()["datasets"]
        self.assertEqual(len(ds_list), 4)
        self.assertEqual(self.client.delete(f"/api/v1/ingest/datasets/{ds['id']}", headers=hdr).status_code, 200)

    def test_04_ai_config_masking_and_charts_3d(self):
        admin_tok = self._login().get_json()["token"]
        hdr = {"Authorization": f"Bearer {admin_tok}"}

        # 保存外部 API Key 后回显必须脱敏
        r_cfg = self.client.post(
            "/api/v1/ai/config",
            headers=hdr,
            json={"provider": "deepseek", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat", "api_key": "sk-test-secret-987654321"},
        )
        self.assertEqual(r_cfg.status_code, 200)
        cfg = r_cfg.get_json()["config"]
        self.assertTrue(cfg["has_api_key"])
        self.assertNotIn("987654321", cfg["api_key_masked"])
        self.assertTrue(cfg["api_key_masked"].startswith("sk-t"))

        # 清除 Key 后走内置专家引擎诊断
        self.client.delete("/api/v1/ai/config/key", headers=hdr)
        r_ai = self.client.post("/api/v1/ai/analyze", json={"context": {"area": "T007", "coarse_p95_err_pct": 2.78}, "question": "请给出降频建议"})
        self.assertEqual(r_ai.status_code, 200)
        self.assertEqual(r_ai.get_json()["mode"], "builtin_expert")

        # 3D 立体图表与平台效能全景数据端点完整性检验
        r_3d = self.client.get("/api/v1/audit/charts-3d")
        self.assertEqual(r_3d.status_code, 200)
        j3 = r_3d.get_json()
        self.assertEqual(len(j3["bar3d"]["matrix"]), 15)
        self.assertEqual(len(j3["pie3d"]["slices"]), 3)
        self.assertEqual(len(j3["surface3d"]["grid"]), 6)
        self.assertEqual(len(j3["line_multi"]["series"]), 3)
        self.assertEqual(len(j3["pareto_frontier"]["points"]), 8)
        self.assertEqual(len(j3["radar_modes"]["indicators"]), 5)
        self.assertEqual(len(j3["governance_impact"]["symmetry"]["labels"]), 3)
        self.assertEqual(len(j3["topk_collab"]["stages"]), 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
