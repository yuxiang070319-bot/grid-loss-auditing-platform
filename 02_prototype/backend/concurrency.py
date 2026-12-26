# -*- coding: utf-8 -*-
"""
企业级高并发防护、分层令牌桶限流与背压治理层（backend/concurrency.py）

核心能力：
  1. 分层令牌桶限流（Token Bucket Rate Limiter）
     - default : 120 req/min, burst 40  （通用只读与仿真接口）
     - ingest  :  30 req/min, burst 10  （文件上传 / Webhook 推送）
     - ai      :  20 req/min, burst  8  （外部大模型诊断与探活）
     - auth    :  20 req/min, burst 10  （登录与改密防爆破）
     按 X-API-Key（哈希截断）或客户端 IP 独立计数，超限返回 HTTP 429 并附带
     Retry-After 与 X-RateLimit-Remaining 响应头；定期清理过期桶防内存泄漏。
  2. 重计算并发槽位背压保护（Bounded Semaphore）
     限制同时执行的重计算请求（上传解析/AI 诊断）最大在途数（默认 16），
     洪峰超限时快速失败返回 HTTP 503（带 Retry-After）防止工作线程雪崩假死。
  3. 有界工作线程池（ThreadPoolExecutor）
     提供带队列背压上限的后台任务提交能力，防止异步任务无界堆积。
  4. 线程安全实时指标快照 get_metrics()
     用于 /api/v1/audit/concurrency 与运维监控接入。
"""

from __future__ import annotations

import atexit
import hashlib
import math
import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple

from flask import g, jsonify, request


@dataclass(frozen=True)
class RateLimitRule:
    tier: str
    rpm: float
    burst: int

    @property
    def refill_per_sec(self) -> float:
        return max(self.rpm, 1.0) / 60.0


class _TokenBucket:
    __slots__ = ("tokens", "last_refill", "last_seen")

    def __init__(self, capacity: float, now: float):
        self.tokens = float(capacity)
        self.last_refill = now
        self.last_seen = now


DEFAULT_TIER_SPEC: Dict[str, Tuple[int, int]] = {
    "default": (120, 40),
    "ingest": (30, 10),
    "ai": (20, 8),
    "auth": (20, 10),
}


def _env_bool(name: str, default: bool = True) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off", "disabled")


def _env_float(name: str, default: float, min_val: float = 0.01) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return max(min_val, float(raw.strip()))
    except ValueError:
        return default


def _env_int(name: str, default: int, min_val: int = 1) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return max(min_val, int(raw.strip()))
    except ValueError:
        return default


class ConcurrencyGuard:
    """线程安全的网关级高并发防护、限流与背压控制器。"""

    def __init__(
        self,
        rate_limit_enabled: bool = True,
        rate_scale: float = 1.0,
        max_heavy_inflight: int = 16,
        heavy_acquire_timeout_sec: float = 0.05,
        worker_pool_size: int = 8,
        max_pending_tasks: Optional[int] = None,
        tiers: Optional[Dict[str, Tuple[float, int]]] = None,
        bucket_ttl_sec: float = 600.0,
        max_buckets: int = 4096,
    ):
        self.rate_limit_enabled = bool(rate_limit_enabled)
        self.rate_scale = max(0.05, float(rate_scale))
        self.max_heavy_inflight = max(1, int(max_heavy_inflight))
        self.heavy_acquire_timeout_sec = max(0.0, float(heavy_acquire_timeout_sec))
        self.bucket_ttl_sec = max(30.0, float(bucket_ttl_sec))
        self.max_buckets = max(64, int(max_buckets))

        base_tiers = tiers or DEFAULT_TIER_SPEC
        self.rules: Dict[str, RateLimitRule] = {}
        for tier_name, (rpm, burst) in base_tiers.items():
            scaled_rpm = max(1.0, float(rpm) * self.rate_scale)
            scaled_burst = max(1, int(round(float(burst) * self.rate_scale)))
            self.rules[tier_name] = RateLimitRule(tier=tier_name, rpm=scaled_rpm, burst=scaled_burst)
        if "default" not in self.rules:
            self.rules["default"] = RateLimitRule(
                tier="default",
                rpm=max(1.0, 120.0 * self.rate_scale),
                burst=max(1, int(round(40 * self.rate_scale))),
            )

        # 令牌桶状态与指标锁
        self._lock = threading.Lock()
        self._buckets: Dict[Tuple[str, str], _TokenBucket] = {}
        self._started_at = time.monotonic()
        self._cleanup_counter = 0

        # 重计算并发槽位背压（BoundedSemaphore）
        self._heavy_sem = threading.BoundedSemaphore(self.max_heavy_inflight)

        # 有界工作线程池（惰性按需初始化 + 进程退出自动回收，避免多实例泄漏线程）
        self.worker_pool_size = max(1, int(worker_pool_size))
        self.max_pending_tasks = max(
            self.worker_pool_size,
            int(max_pending_tasks) if max_pending_tasks is not None else self.worker_pool_size * 4,
        )
        self._executor: Optional[ThreadPoolExecutor] = None
        self._executor_lock = threading.Lock()
        self._task_sem = threading.BoundedSemaphore(self.max_pending_tasks)
        self._pending_tasks = 0
        atexit.register(self.shutdown, False)

        # 运行指标
        self._inflight_total = 0
        self._inflight_heavy = 0
        self._total_requests = 0
        self._rate_limited_429 = 0
        self._shed_503 = 0
        self._tier_counts: Dict[str, Dict[str, int]] = {
            t: {"requests": 0, "rate_limited_429": 0, "shed_503": 0}
            for t in self.rules
        }

    @classmethod
    def from_env(cls) -> "ConcurrencyGuard":
        enabled = _env_bool("GRIDLOSS_RATE_LIMIT_ENABLED", True)
        rate_scale = _env_float("GRIDLOSS_RATE_LIMIT_SCALE", 1.0, min_val=0.05)
        max_heavy = _env_int("GRIDLOSS_MAX_HEAVY_INFLIGHT", 16, min_val=1)
        acquire_timeout = _env_float("GRIDLOSS_HEAVY_ACQUIRE_TIMEOUT", 0.05, min_val=0.0)
        pool_size = _env_int("GRIDLOSS_WORKER_POOL_SIZE", 8, min_val=1)
        return cls(
            rate_limit_enabled=enabled,
            rate_scale=rate_scale,
            max_heavy_inflight=max_heavy,
            heavy_acquire_timeout_sec=acquire_timeout,
            worker_pool_size=pool_size,
        )

    @staticmethod
    def classify_request(path: str, method: str) -> Tuple[str, bool]:
        """根据路径与方法返回 (rate_limit_tier, is_heavy_compute)。"""
        m = (method or "GET").upper()
        p = (path or "/").rstrip("/") or "/"

        if m == "POST" and p in ("/api/v1/ingest/upload", "/api/v1/ingest/webhook"):
            return "ingest", True
        if m == "POST" and p in ("/api/v1/ai/analyze", "/api/v1/ai/test"):
            return "ai", True
        if m == "POST" and p in ("/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/auth/change-password"):
            return "auth", False
        return "default", False

    @staticmethod
    def extract_client_identity(req=None, tier: str = "default") -> str:
        """
        识别限流客户端身份（防伪造请求头绕过限流与防爆破）：
          - 默认仅信任真实套接字 IP（request.remote_addr），仅当显式开启 GRIDLOSS_TRUST_PROXY=1 时解析受信任代理的 X-Forwarded-For。
          - auth 层（登录/注册/改密）严格绑定客户端源 IP，禁止通过随机 X-API-Key 头绕过口令防爆破。
          - 外部系统接入带 X-API-Key 时，仅当未同时携带 Authorization Bearer 头且不在 auth 层时，按 ip + key 摘要复合计桶。
        """
        r = req or request
        remote = ((r.remote_addr or "unknown").strip() or "unknown")[:64]
        if _env_bool("GRIDLOSS_TRUST_PROXY", False):
            xff = (r.headers.get("X-Forwarded-For") or "").strip()
            if xff:
                cand_ip = xff.split(",")[0].strip()[:64]
                if cand_ip:
                    remote = cand_ip

        if tier == "auth":
            return f"ip:{remote}"

        auth_hdr = (r.headers.get("Authorization") or "").strip()
        raw_api_key = (r.headers.get("X-API-Key") or "").strip()
        if raw_api_key and not auth_hdr.lower().startswith("bearer "):
            digest = hashlib.sha256(raw_api_key.encode("utf-8")).hexdigest()[:16]
            return f"ip:{remote}:ak:{digest}"
        return f"ip:{remote}"

    def _evict_stale_buckets_locked(self, now: float) -> None:
        cutoff = now - self.bucket_ttl_sec
        stale = [k for k, b in self._buckets.items() if b.last_seen < cutoff]
        for k in stale:
            del self._buckets[k]
        # 若仍超上限，淘汰最久未活跃的桶，防止高基数 IP 攻击 OOM
        if len(self._buckets) > self.max_buckets:
            overflow = len(self._buckets) - self.max_buckets
            oldest = sorted(self._buckets.items(), key=lambda kv: kv[1].last_seen)[:overflow]
            for k, _ in oldest:
                del self._buckets[k]

    def check_rate_limit(self, tier: str, client_id: str, now: Optional[float] = None) -> Tuple[bool, int, int, int]:
        """
        执行令牌桶扣减检查。
        返回: (allowed, remaining_tokens, limit_rpm_int, retry_after_sec)
        """
        rule = self.rules.get(tier) or self.rules["default"]
        if not self.rate_limit_enabled:
            return True, rule.burst, int(round(rule.rpm)), 0

        ts = time.monotonic() if now is None else float(now)
        key = (rule.tier, client_id)

        with self._lock:
            self._cleanup_counter += 1
            if self._cleanup_counter >= 200 or len(self._buckets) > self.max_buckets:
                self._cleanup_counter = 0
                self._evict_stale_buckets_locked(ts)

            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = _TokenBucket(capacity=rule.burst, now=ts)
                self._buckets[key] = bucket
            else:
                elapsed = max(0.0, ts - bucket.last_refill)
                if elapsed > 0.0:
                    bucket.tokens = min(float(rule.burst), bucket.tokens + elapsed * rule.refill_per_sec)
                    bucket.last_refill = ts
                bucket.last_seen = ts

            if bucket.tokens >= 1.0:
                bucket.tokens -= 1.0
                remaining = max(0, int(math.floor(bucket.tokens)))
                return True, remaining, int(round(rule.rpm)), 0

            deficit = 1.0 - bucket.tokens
            retry_after = max(1, int(math.ceil(deficit / rule.refill_per_sec)))
            return False, 0, int(round(rule.rpm)), retry_after

    def before_request(self):
        """Flask before_request 钩子：执行计数、分层限流与重计算背压槽位抢占。"""
        tier, is_heavy = self.classify_request(request.path, request.method)
        client_id = self.extract_client_identity(request, tier=tier)

        with self._lock:
            self._total_requests += 1
            self._inflight_total += 1
            tstat = self._tier_counts.setdefault(
                tier, {"requests": 0, "rate_limited_429": 0, "shed_503": 0}
            )
            tstat["requests"] += 1

        g._cg_tracked_total = True
        g._cg_acquired_heavy = False
        g._cg_tier = tier

        # 1) 分层令牌桶限流检查
        allowed, remaining, limit_rpm, retry_after = self.check_rate_limit(tier, client_id)
        g._cg_ratelimit_headers = {
            "X-RateLimit-Limit": str(limit_rpm),
            "X-RateLimit-Remaining": str(remaining),
            "X-RateLimit-Tier": tier,
        }
        if not allowed:
            with self._lock:
                self._rate_limited_429 += 1
                self._tier_counts[tier]["rate_limited_429"] += 1
            resp = jsonify({
                "ok": False,
                "code": "RATE_LIMITED",
                "tier": tier,
                "retry_after": retry_after,
                "error": f"请求过于频繁（{tier} 层限流触发），请在 {retry_after} 秒后重试",
            })
            resp.status_code = 429
            resp.headers["Retry-After"] = str(retry_after)
            resp.headers["X-RateLimit-Remaining"] = "0"
            resp.headers["X-RateLimit-Limit"] = str(limit_rpm)
            resp.headers["X-RateLimit-Tier"] = tier
            return resp

        # 2) 重计算并发槽位背压保护（BoundedSemaphore）
        if is_heavy:
            acquired = self._heavy_sem.acquire(
                blocking=self.heavy_acquire_timeout_sec > 0.0,
                timeout=self.heavy_acquire_timeout_sec,
            ) if self.heavy_acquire_timeout_sec > 0.0 else self._heavy_sem.acquire(blocking=False)

            if not acquired:
                with self._lock:
                    self._shed_503 += 1
                    self._tier_counts[tier]["shed_503"] += 1
                retry_sec = 2
                resp = jsonify({
                    "ok": False,
                    "code": "OVERLOADED_BACKPRESSURE",
                    "tier": tier,
                    "retry_after": retry_sec,
                    "max_heavy_inflight": self.max_heavy_inflight,
                    "error": f"当前重计算并发槽位已满（上限 {self.max_heavy_inflight}），系统已启动背压过载保护，请稍后重试",
                })
                resp.status_code = 503
                resp.headers["Retry-After"] = str(retry_sec)
                resp.headers["X-RateLimit-Remaining"] = str(remaining)
                resp.headers["X-RateLimit-Limit"] = str(limit_rpm)
                resp.headers["X-RateLimit-Tier"] = tier
                return resp

            g._cg_acquired_heavy = True
            with self._lock:
                self._inflight_heavy += 1

        return None

    def apply_response_headers(self, resp):
        """在 Flask after_request 中附加标准限流响应头（不覆盖 429/503 已设头）。"""
        hdrs = getattr(g, "_cg_ratelimit_headers", None)
        if hdrs:
            for k, v in hdrs.items():
                if k not in resp.headers:
                    resp.headers[k] = v
        return resp

    def teardown_request(self, _exc: Optional[BaseException] = None) -> None:
        """Flask teardown_request 钩子：严格配对释放重计算槽位与在途计数。"""
        if getattr(g, "_cg_acquired_heavy", False):
            g._cg_acquired_heavy = False
            try:
                self._heavy_sem.release()
            except ValueError:
                pass
            with self._lock:
                self._inflight_heavy = max(0, self._inflight_heavy - 1)

        if getattr(g, "_cg_tracked_total", False):
            g._cg_tracked_total = False
            with self._lock:
                self._inflight_total = max(0, self._inflight_total - 1)

    def submit_bounded(self, fn: Callable[..., Any], *args: Any, timeout: float = 0.05, **kwargs: Any) -> Future:
        """
        向有界工作线程池提交后台任务；若待执行任务已满则立即抛出 RuntimeError（背压拒绝）。
        """
        acquired = self._task_sem.acquire(blocking=timeout > 0.0, timeout=timeout) if timeout > 0.0 else self._task_sem.acquire(blocking=False)
        if not acquired:
            raise RuntimeError(f"后台有界工作队列已满（max_pending_tasks={self.max_pending_tasks}）")

        with self._lock:
            self._pending_tasks += 1

        def _wrapped():
            try:
                return fn(*args, **kwargs)
            finally:
                with self._lock:
                    self._pending_tasks = max(0, self._pending_tasks - 1)
                try:
                    self._task_sem.release()
                except ValueError:
                    pass

        try:
            with self._executor_lock:
                if self._executor is None:
                    self._executor = ThreadPoolExecutor(
                        max_workers=self.worker_pool_size,
                        thread_name_prefix="gridloss-worker",
                    )
                pool = self._executor
            return pool.submit(_wrapped)
        except Exception:
            with self._lock:
                self._pending_tasks = max(0, self._pending_tasks - 1)
            try:
                self._task_sem.release()
            except ValueError:
                pass
            raise

    def shutdown(self, wait: bool = False) -> None:
        with self._executor_lock:
            if self._executor is not None:
                self._executor.shutdown(wait=wait)
                self._executor = None

    def get_metrics(self) -> Dict[str, Any]:
        """返回线程安全的实时高并发与背压运行指标快照。"""
        now = time.monotonic()
        with self._lock:
            inflight_total = self._inflight_total
            inflight_heavy = self._inflight_heavy
            total_requests = self._total_requests
            rate_limited_429 = self._rate_limited_429
            shed_503 = self._shed_503
            active_buckets = len(self._buckets)
            pending_tasks = self._pending_tasks
            per_tier = {k: dict(v) for k, v in self._tier_counts.items()}

        return {
            "inflight_total": inflight_total,
            "inflight_heavy": inflight_heavy,
            "max_heavy_inflight": self.max_heavy_inflight,
            "total_requests": total_requests,
            "rate_limited_429": rate_limited_429,
            "shed_503": shed_503,
            "uptime_sec": round(now - self._started_at, 2),
            "active_buckets": active_buckets,
            "rate_limit_enabled": self.rate_limit_enabled,
            "rate_scale": self.rate_scale,
            "tiers": {
                k: {"rpm": round(r.rpm, 2), "burst": r.burst}
                for k, r in self.rules.items()
            },
            "per_tier_stats": per_tier,
            "worker_pool": {
                "max_workers": self.worker_pool_size,
                "pending_tasks": pending_tasks,
                "max_pending_tasks": self.max_pending_tasks,
            },
        }
