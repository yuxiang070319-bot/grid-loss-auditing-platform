# -*- coding: utf-8 -*-
"""
低压台区线损精益审计平台 V2 · 高并发压力测试与安全审计套件（tests/test_stress_and_security.py）
实测覆盖：
  1. 自助注册安全审计（防 role=admin 越权提权、重复用户名 409、非法字符/短密码 400）
  2. 纯本地算力隐私锁审计（默认 local_only_mode=True 强阻断公网端点，仅放行 127.0.0.1/私有网段）
  3. 40 线程高并发混合压力测试（读仿真 + 写审计入库 + SQLite WAL 并发 0 锁冲突 + QPS / P50 / P95 / P99 实测）
  4. 突发洪峰限流保护（HTTP 429 + Retry-After）与重计算槽位背压保护（HTTP 503 + 槽位归零不泄漏）
  5. 四大 AI 协议（OpenAI / Gemini / Anthropic / Custom HTTP）请求构造与响应解析验证
"""

import io
import json
import statistics
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROTO_DIR = Path(__file__).resolve().parent.parent
if str(PROTO_DIR) not in sys.path:
    sys.path.insert(0, str(PROTO_DIR))

from backend import create_app
from backend.ai_service import AIService
from backend.concurrency import ConcurrencyGuard


class TestStressAndSecurityV2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(runtime_dir=Path(self.tmp.name))
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_01_self_registration_anti_privilege_escalation(self):
        # 1) 尝试传 role='admin' 越权注册：必须被强制锁定为只读 viewer（与说明书严格一致）
        r_reg = self.client.post(
            "/api/v1/auth/register",
            json={"username": "ops_tester", "password": "SafePassword123", "display_name": "台区运维员", "role": "admin"},
        )
        self.assertEqual(r_reg.status_code, 201)
        body = r_reg.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["user"]["role"], "viewer")
        tok = body["token"]

        # 2) 验证该注册用户无法访问仅限 admin 的用户管理接口及 engineer 写接口（必须 403）
        r_admin_only = self.client.get("/api/v1/auth/users", headers={"Authorization": f"Bearer {tok}"})
        self.assertEqual(r_admin_only.status_code, 403)
        self.assertEqual(self.client.post("/api/v1/auth/api-keys", headers={"Authorization": f"Bearer {tok}"}, json={"name": "k"}).status_code, 403)

        # 3) 重复用户名注册必须 409
        r_dup = self.client.post(
            "/api/v1/auth/register",
            json={"username": "ops_tester", "password": "AnotherPassword123"},
        )
        self.assertEqual(r_dup.status_code, 409)

        # 4) 短密码或非法字符用户名必须 400
        r_bad = self.client.post("/api/v1/auth/register", json={"username": "bad user!", "password": "123"})
        self.assertEqual(r_bad.status_code, 400)

        # 5) 组织角色分配：必须强制提供管理员二次身份认证密码，不传密码必须被 403 拦截
        adm_tok = self.client.post("/api/v1/auth/login", json={"username": "admin", "password": "GridLoss@2026"}).get_json()["token"]
        adm_hdr = {"Authorization": f"Bearer {adm_tok}"}
        uid = body["user"]["id"]
        self.assertEqual(self.client.patch(f"/api/v1/auth/users/{uid}/role", headers=adm_hdr, json={"role": "admin"}).status_code, 403)
        r_promote = self.client.patch(
            f"/api/v1/auth/users/{uid}/role",
            headers=adm_hdr,
            json={"role": "admin", "admin_password": "GridLoss@2026"},
        )
        self.assertEqual(r_promote.status_code, 200)
        self.assertEqual(r_promote.get_json()["user"]["role"], "admin")
        # 提权后再次访问用户管理接口必须 200
        self.assertEqual(self.client.get("/api/v1/auth/users", headers={"Authorization": f"Bearer {tok}"}).status_code, 200)
        # 降回只读员工 viewer，并验证禁止把最后一个 admin(id=1) 降级
        self.assertEqual(
            self.client.patch(f"/api/v1/auth/users/{uid}/role", headers=adm_hdr, json={"role": "viewer", "admin_password": "GridLoss@2026"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.patch("/api/v1/auth/users/1/role", headers=adm_hdr, json={"role": "viewer", "admin_password": "GridLoss@2026"}).status_code,
            400,
        )

    def test_02_local_only_privacy_lock_and_multi_protocol_adapters(self):
        # 登录 admin
        tok = self.client.post("/api/v1/auth/login", json={"username": "admin", "password": "GridLoss@2026"}).get_json()["token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        # 1) 默认开启纯本地隐私锁：即使配置公网 DeepSeek + Key，也必须零出网拦截
        r_cfg = self.client.post(
            "/api/v1/ai/config",
            headers=hdr,
            json={
                "provider": "deepseek",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "api_key": "sk-dummy-test-key-9999",
                "local_only_mode": True,
            },
        )
        self.assertEqual(r_cfg.status_code, 200)
        cfg = r_cfg.get_json()["config"]
        self.assertTrue(cfg["local_only_mode"])
        self.assertNotIn("sk-dummy-test-key-9999", json.dumps(cfg))

        r_test = self.client.post("/api/v1/ai/test", headers=hdr, json={})
        self.assertEqual(r_test.status_code, 200)
        self.assertEqual(r_test.get_json()["mode"], "local_only_blocked")

        r_ana = self.client.post("/api/v1/ai/analyze", headers=hdr, json={"context": {"area": "T007"}, "question": "测试隐私锁"})
        self.assertEqual(r_ana.status_code, 200)
        self.assertEqual(r_ana.get_json()["mode"], "builtin_expert_local_only")

        # 防存储密钥外带测试：传入自定义 base_url 且未传新 api_key 时必须被 400 拦截，严禁把库内已存 Key 发往未知地址
        r_exfil = self.client.post(
            "/api/v1/ai/analyze",
            headers=hdr,
            json={"base_url": "http://127.0.0.1:9999/steal", "question": "exfil"},
        )
        self.assertEqual(r_exfil.status_code, 400)

        # 未登录匿名用户（独立无 Cookie 客户端）试图覆盖自定义外部参数必须被 401 拦截
        anon_client = self.app.test_client()
        r_anon_ov = anon_client.post("/api/v1/ai/analyze", json={"base_url": "http://127.0.0.1:9999", "api_key": "k"})
        self.assertEqual(r_anon_ov.status_code, 401)

        # 2) 验证 4 大主流协议构造与响应解析均精准无误
        ep1, h1, p1 = AIService._build_protocol_request("openai_compatible", "https://api.openai.com/v1", "gpt-4o-mini", "sk-1", "sys", "usr")
        self.assertTrue(ep1.endswith("/chat/completions"))
        self.assertEqual(h1["Authorization"], "Bearer sk-1")
        self.assertEqual(AIService._extract_protocol_response("openai_compatible", {"choices": [{"message": {"content": "OK-OAI"}}]}), "OK-OAI")

        ep2, h2, p2 = AIService._build_protocol_request("gemini_native", "https://generativelanguage.googleapis.com/v1beta", "gemini-2.5-flash", "AIza-1", "sys", "usr")
        self.assertIn("models/gemini-2.5-flash:generateContent", ep2)
        self.assertEqual(h2["x-goog-api-key"], "AIza-1")
        self.assertEqual(AIService._extract_protocol_response("gemini_native", {"candidates": [{"content": {"parts": [{"text": "OK-GEM"}]}}]}), "OK-GEM")

        ep3, h3, p3 = AIService._build_protocol_request("anthropic_native", "https://api.anthropic.com/v1", "claude-3-5-sonnet-latest", "sk-ant-1", "sys", "usr")
        self.assertTrue(ep3.endswith("/messages"))
        self.assertEqual(h3["x-api-key"], "sk-ant-1")
        self.assertEqual(h3["anthropic-version"], "2023-06-01")
        self.assertEqual(AIService._extract_protocol_response("anthropic_native", {"content": [{"type": "text", "text": "OK-CLD"}]}), "OK-CLD")

        ep4, h4, p4 = AIService._build_protocol_request("custom_http", "http://127.0.0.1:8080/infer", "local-llm", "tok-9", "sys", "usr", auth_header="X-Custom-Token")
        self.assertEqual(h4["X-Custom-Token"], "tok-9")
        self.assertEqual(AIService._extract_protocol_response("custom_http", {"output": {"text": "OK-CUST"}}), "OK-CUST")

    def test_03_high_concurrency_stress_40_threads_wal_and_metrics(self):
        # 40 线程 × 400 次高并发混合请求（读 3D 图表 + 实时仿真 + 100 次 SQLite WAL 并发写入）
        self.app.extensions["concurrency_guard"] = ConcurrencyGuard(
            rate_limit_enabled=True, rate_scale=20.0, max_heavy_inflight=40, heavy_acquire_timeout_sec=0.5
        )

        latencies_ms = []
        errors = []
        status_counts = {}
        lock = threading.Lock()

        def worker(i: int):
            c = self.app.test_client()
            t0 = time.perf_counter()
            try:
                if i % 4 == 0:
                    r = c.get("/api/v1/audit/charts-3d")
                elif i % 4 == 1:
                    r = c.post("/api/v1/audit/simulate/meter", json={"meter_id": "M1", "step_min": 60, "delta_pct": 2.0})
                elif i % 4 == 2:
                    r = c.post("/api/v1/audit/simulate/triage", json={"area": "T007", "scenario": "cross_day_shift", "magnitude_pct": 1.5})
                else:
                    # 并发写入 SQLite audit_logs（通过 AI 本地专家分析触发写库）
                    r = c.post("/api/v1/ai/analyze", json={"context": {"area": f"T{(i%15)+1:03d}"}, "question": f"并发压测#{i}"})
                dt = (time.perf_counter() - t0) * 1000.0
                with lock:
                    latencies_ms.append(dt)
                    status_counts[r.status_code] = status_counts.get(r.status_code, 0) + 1
                    if r.status_code >= 500:
                        errors.append(f"HTTP {r.status_code}: {r.get_data(as_text=True)[:120]}")
            except Exception as e:
                with lock:
                    errors.append(str(e))

        total_reqs = 400
        t_start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=40) as pool:
            list(pool.map(worker, range(total_reqs)))
        wall_sec = max(time.perf_counter() - t_start, 1e-6)

        latencies_ms.sort()
        p50 = latencies_ms[int(len(latencies_ms) * 0.50)]
        p95 = latencies_ms[int(len(latencies_ms) * 0.95)]
        p99 = latencies_ms[min(len(latencies_ms) - 1, int(len(latencies_ms) * 0.99))]
        qps = total_reqs / wall_sec

        metrics = self.client.get("/api/v1/audit/concurrency").get_json()
        print(
            f"\n[STRESS TEST 40-THREADS x {total_reqs} REQS] "
            f"wall={wall_sec:.2f}s | QPS={qps:.1f} req/s | "
            f"P50={p50:.1f}ms | P95={p95:.1f}ms | P99={p99:.1f}ms | "
            f"HTTP_200={status_counts.get(200, 0)} | 5xx_errors={len(errors)} | "
            f"SQLite_mode={metrics['database']['journal_mode']} | inflight_leak={metrics['inflight_heavy']}"
        )

        self.assertEqual(len(errors), 0, f"高并发下出现 5xx 或锁错误: {errors[:3]}")
        self.assertEqual(status_counts.get(200, 0), total_reqs)
        self.assertEqual(metrics["inflight_heavy"], 0)
        self.assertEqual(metrics["database"]["journal_mode"].lower(), "wal")

    def test_04_rate_limit_429_and_backpressure_503_protection(self):
        # 1) 测试突发流量触发标准 429 限流（防刷雪崩）
        guard = ConcurrencyGuard(rate_limit_enabled=True, rate_scale=1.0, max_heavy_inflight=2, heavy_acquire_timeout_sec=0.01)
        self.app.extensions["concurrency_guard"] = guard
        codes = []
        retry_after_seen = False
        for _ in range(15):
            r = self.client.post("/api/v1/ai/analyze", json={"context": {}, "question": "burst"}, headers={"X-Forwarded-For": "10.9.8.7"})
            codes.append(r.status_code)
            if r.status_code == 429 and r.headers.get("Retry-After"):
                retry_after_seen = True
        self.assertIn(429, codes, "突发超限流量应触发 HTTP 429 限流保护")
        self.assertTrue(retry_after_seen, "429 响应应携带标准 Retry-After 响应头")

        # 2) 测试重计算槽位满载时触发 HTTP 503 快速背压且释放后归零
        guard2 = ConcurrencyGuard(rate_limit_enabled=False, max_heavy_inflight=1, heavy_acquire_timeout_sec=0.01)
        self.app.extensions["concurrency_guard"] = guard2
        acquired = guard2._heavy_sem.acquire(blocking=False)
        self.assertTrue(acquired)
        try:
            r503 = self.client.post("/api/v1/ai/analyze", json={"context": {}, "question": "overload"})
            self.assertEqual(r503.status_code, 503)
            self.assertTrue(bool(r503.headers.get("Retry-After")))
            self.assertEqual(r503.get_json()["code"], "OVERLOADED_BACKPRESSURE")
        finally:
            guard2._heavy_sem.release()
        self.assertEqual(guard2.get_metrics()["inflight_heavy"], 0)

    def test_05_all_format_ingestion_admin_reauth_delete_and_alerts(self):
        import zipfile
        # 1) 管理员登录 + 注册一个员工用于测试二次认证删除
        adm_tok = self.client.post("/api/v1/auth/login", json={"username": "admin", "password": "GridLoss@2026"}).get_json()["token"]
        adm_hdr = {"Authorization": f"Bearer {adm_tok}"}
        reg = self.client.post("/api/v1/auth/register", json={"username": "emp_temp", "password": "EmpPassword99"}).get_json()
        emp_id = reg["user"]["id"]
        emp_tok = reg["token"]

        # 无二次密码或错误密码删除员工必须被 403 拒绝
        self.assertEqual(self.client.delete(f"/api/v1/auth/users/{emp_id}", headers=adm_hdr, json={"admin_password": "wrong"}).status_code, 403)
        # 正确二次认证密码删除员工成功，且员工会话立即失效
        r_del = self.client.delete(f"/api/v1/auth/users/{emp_id}", headers=adm_hdr, json={"admin_password": "GridLoss@2026"})
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {emp_tok}"}).status_code, 401)

        # 2) 测试扩大后的全格式本地解析：TSV / TXT(分号) / JSONL / XML / ZIP
        p96 = [round(1.0 + 0.3 * (i % 6), 3) for i in range(96)]
        cols = ["户号", "台区", "日期"] + [f"p_{i}" for i in range(96)]
        row_vals = ["M_CN_01", "T003", "2025-12-01"] + [str(v) for v in p96]

        tsv_bytes = ("\t".join(cols) + "\n" + "\t".join(row_vals) + "\n").encode("utf-8")
        txt_bytes = (";".join(cols) + "\n" + ";".join(row_vals) + "\n").encode("gb18030")
        jsonl_bytes = (json.dumps({"meter_id": "M_JL", "area_id": "T007", "date": "2025-12-02", "power_series": p96}) + "\n").encode("utf-8")
        xml_bytes = (
            f"<records><record meter_id='M_XML' area_id='T003' date='2025-12-03'>"
            f"<power_series>{','.join(str(v) for v in p96)}</power_series></record></records>"
        ).encode("utf-8")
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("batch/a.tsv", tsv_bytes)
            zf.writestr("batch/b.jsonl", jsonl_bytes)
        zip_bytes = zip_buf.getvalue()

        for fname, raw in [
            ("test_meter.tsv", tsv_bytes),
            ("test_meter.txt", txt_bytes),
            ("test_meter.jsonl", jsonl_bytes),
            ("test_meter.xml", xml_bytes),
            ("test_batch.zip", zip_bytes),
        ]:
            r_up = self.client.post(
                "/api/v1/ingest/upload",
                headers=adm_hdr,
                data={"file": (io.BytesIO(raw), fname), "step_min": "60", "delta_pct": "2.0"},
                content_type="multipart/form-data",
            )
            self.assertEqual(r_up.status_code, 201, f"{fname} 导入失败: {r_up.get_data(as_text=True)}")

        # 3) 测试实时线损警报汇总接口
        r_al = self.client.get("/api/v1/audit/alerts")
        self.assertEqual(r_al.status_code, 200)
        al_body = r_al.get_json()
        self.assertGreaterEqual(al_body["summary"]["critical_count"], 3)
        self.assertGreaterEqual(len(al_body["alerts"]), 6)

    def test_06_bugfix_regression_contracts_fk_validation_and_docker_host(self):
        import openpyxl
        from backend.ai_service import _is_local_or_private_url

        adm_tok = self.client.post("/api/v1/auth/login", json={"username": "admin", "password": "GridLoss@2026"}).get_json()["token"]
        adm_hdr = {"Authorization": f"Bearer {adm_tok}"}

        # 1) 删除曾签发过 API Key 的员工账号必须返回 200（不可 500 外键冲突），且其 API Key 同步失效；同时验证跨用户越权吊销拦截
        r_create_emp = self.client.post(
            "/api/v1/auth/users",
            headers=adm_hdr,
            json={"username": "emp_with_key", "password": "EmpKeyPass123", "role": "engineer", "display_name": "工程师甲"},
        )
        self.assertEqual(r_create_emp.status_code, 201)
        emp_id = r_create_emp.get_json()["user"]["id"]
        emp_tok = self.client.post("/api/v1/auth/login", json={"username": "emp_with_key", "password": "EmpKeyPass123"}).get_json()["token"]
        emp_hdr = {"Authorization": f"Bearer {emp_tok}"}
        rk = self.client.post("/api/v1/auth/api-keys", headers=emp_hdr, json={"name": "emp-ttu-key", "scope": "ingest,audit"})
        self.assertEqual(rk.status_code, 201)
        emp_api_key = rk.get_json()["api_key_item"]["api_key"]

        # 管理员创建的生产 Key，普通工程师无权越权吊销（必须 403）
        adm_key_id = self.client.post("/api/v1/auth/api-keys", headers=adm_hdr, json={"name": "prod-admin-key"}).get_json()["api_key_item"]["id"]
        self.assertEqual(self.client.delete(f"/api/v1/auth/api-keys/{adm_key_id}", headers=emp_hdr).status_code, 403)

        # 非法 scope 必须返回 400
        self.assertEqual(
            self.client.post("/api/v1/auth/api-keys", headers=emp_hdr, json={"name": "bad-scope", "scope": "*"}).status_code,
            400,
        )

        # 改密时，同账号其他登录会话立即失效
        tok_other = self.client.post("/api/v1/auth/login", json={"username": "emp_with_key", "password": "EmpKeyPass123"}).get_json()["token"]
        self.assertEqual(
            self.client.post("/api/v1/auth/change-password", headers=emp_hdr, json={"old_password": "EmpKeyPass123", "new_password": "EmpKeyPass456"}).status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_other}"}).status_code, 401)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=emp_hdr).status_code, 200)

        # 管理员二次认证删除该员工成功且其 API Key 被同步撤销
        r_del = self.client.delete(f"/api/v1/auth/users/{emp_id}", headers=adm_hdr, json={"admin_password": "GridLoss@2026"})
        self.assertEqual(r_del.status_code, 200)
        r_wh = self.client.post(
            "/api/v1/ingest/webhook",
            headers={"X-API-Key": emp_api_key},
            json={"records": [{"area_id": "T003", "meter_id": "M1", "power_series": [1.0] * 96}]},
        )
        self.assertEqual(r_wh.status_code, 401)

        # 2) 前后端契约字段对齐：simulate/triage 与 upload summary
        r_tri = self.client.post("/api/v1/audit/simulate/triage", json={"area": "T007", "scenario": "true_theft", "magnitude_pct": 2.0})
        self.assertEqual(r_tri.status_code, 200)
        tj = r_tri.get_json()
        self.assertEqual(tj["status"], "CONFIRMED_TRUE_ANOMALY")
        self.assertEqual(tj["verdict"], "TRUE_ANOMALY_DISPATCH")
        for k in ("action", "reason", "band_1d_pp", "band_3d_pp", "lam_3d_pct", "lam_3d_telescoping_pct"):
            self.assertIn(k, tj)
            self.assertIsNotNone(tj[k])

        tpl = self.client.get("/api/v1/ingest/template").data
        r_up = self.client.post(
            "/api/v1/ingest/upload",
            headers=adm_hdr,
            data={"file": (io.BytesIO(tpl), "tpl.csv")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_up.status_code, 201)
        sm = r_up.get_json()["dataset"]["summary"]
        self.assertEqual(sm["total_ref_pos_kwh"], sm["total_ref_kwh"])
        self.assertEqual(sm["mode_a_point_saving_pct"], sm["mode_a_net_saving_pct"])

        # 3) 非法参数与畸形载荷全部优雅返回 400（严禁 500 崩溃）
        self.assertEqual(self.client.post("/api/v1/audit/simulate/symmetry", json={"step_min": 45}).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/audit/simulate/symmetry", json={"lambda_pct": 100}).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/audit/simulate/meter", json={"step_min": "abc"}).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/audit/simulate/triage", json={"scenario": "invalid"}).status_code, 400)
        self.assertEqual(self.client.get("/api/v1/audit/logs?limit=abc", headers=adm_hdr).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/ingest/webhook", headers=adm_hdr, json=[1, 2, 3]).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/ai/analyze", json=[1, 2, 3]).status_code, 400)
        self.assertEqual(self.client.post("/api/simulate_meter", json={"step_min": "bad"}).status_code, 400)

        # 空 Excel 表格安全拦截 400
        wb = openpyxl.Workbook()
        xbuf = io.BytesIO()
        wb.save(xbuf)
        xbuf.seek(0)
        self.assertEqual(
            self.client.post(
                "/api/v1/ingest/upload",
                headers=adm_hdr,
                data={"file": (xbuf, "empty.xlsx")},
                content_type="multipart/form-data",
            ).status_code,
            400,
        )

        # 4) Docker 宿主机本地大模型网关应被隐私锁识别为本地网段，云元数据地址 169.254.169.254 / 100.100.100.200 必须被严格拉黑
        self.assertTrue(_is_local_or_private_url("http://host.docker.internal:11434/v1"))
        self.assertFalse(_is_local_or_private_url("https://api.openai.com/v1"))
        self.assertFalse(_is_local_or_private_url("http://169.254.169.254/latest/meta-data/"))
        self.assertFalse(_is_local_or_private_url("http://100.100.100.200/latest/meta-data/"))
        self.assertFalse(_is_local_or_private_url("http://0.0.0.0:11434/v1"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
