# -*- coding: utf-8 -*-
"""
全协议通用外部大模型 API Key 适配层与 AI 深度诊断分析服务（backend/ai_service.py）

核心特性：
  1. 原生预设覆盖市面上全部主流大模型厂商（绝不硬编码真实 API Key）：
     - openai / gemini / deepseek / doubao(火山方舟) / qwen(通义千问)
     - anthropic(Claude) / zhipu(智谱GLM) / moonshot(Kimi) / siliconflow(硅基流动)
     - ollama(本地免 Key) / custom(任意自定义端点与协议)
  2. 真正的多协议路由器 _dispatch_llm_request：
     - openai_compatible : POST {base_url}/chat/completions + Authorization: Bearer {key}
     - gemini_native     : POST {base_url}/models/{model}:generateContent + x-goog-api-key: {key}
     - anthropic_native  : POST {base_url}/messages + x-api-key: {key} & anthropic-version: 2023-06-01
     - custom_http       : 自定义认证头 + 多格式通用 JSON 响应字段自动提取
  3. 凭证安全治理：
     - 持久化至 SQLite ai_settings 表（含旧库自动平滑加列迁移）；
     - 所有接口、日志、错误信息均对 API Key 脱敏，绝不明文回显或泄露；
     - 未配 Key 或外网不可达时自动降级为内置确定性电力计量专家规则引擎。
"""

from __future__ import annotations

import ipaddress
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from .db import Database, utc_now_iso


SUPPORTED_PROTOCOLS: Tuple[str, ...] = (
    "openai_compatible",
    "gemini_native",
    "anthropic_native",
    "custom_http",
)

PROTOCOL_ALIASES: Dict[str, str] = {
    "openai": "openai_compatible",
    "openai_compatible": "openai_compatible",
    "deepseek": "openai_compatible",
    "doubao": "openai_compatible",
    "qwen": "openai_compatible",
    "zhipu": "openai_compatible",
    "moonshot": "openai_compatible",
    "siliconflow": "openai_compatible",
    "ollama": "openai_compatible",
    "gemini": "gemini_native",
    "gemini_native": "gemini_native",
    "google": "gemini_native",
    "anthropic": "anthropic_native",
    "anthropic_native": "anthropic_native",
    "claude": "anthropic_native",
    "custom": "custom_http",
    "custom_http": "custom_http",
}

PROVIDER_PRESETS: Dict[str, Dict[str, Any]] = {
    "builtin_expert": {
        "id": "builtin_expert",
        "name": "内置本地电力专家引擎（零延迟免配）",
        "protocol": "openai_compatible",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "GridLoss-Local-Expert-V2",
        "suggested_models": ["GridLoss-Local-Expert-V2"],
        "requires_api_key": False,
        "auth_header": "",
        "description": "纯本地确定性电力线损诊断专家引擎，毫秒级响应、零数据出域、免任何外部依赖",
    },
    "openai": {
        "id": "openai",
        "name": "OpenAI",
        "protocol": "openai_compatible",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "suggested_models": ["gpt-4o-mini", "gpt-4o", "o3-mini"],
        "requires_api_key": True,
        "auth_header": "Authorization",
        "description": "OpenAI 官方标准 Chat Completions 接口",
    },
    "gemini": {
        "id": "gemini",
        "name": "Google Gemini",
        "protocol": "gemini_native",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "default_model": "gemini-2.5-flash",
        "suggested_models": ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"],
        "requires_api_key": True,
        "auth_header": "x-goog-api-key",
        "description": "Google Gemini 原生 generateContent 协议（x-goog-api-key 鉴权）",
    },
    "deepseek": {
        "id": "deepseek",
        "name": "DeepSeek",
        "protocol": "openai_compatible",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "suggested_models": ["deepseek-chat", "deepseek-reasoner"],
        "requires_api_key": True,
        "auth_header": "Authorization",
        "description": "DeepSeek 官方接口（兼容 OpenAI / DeepSeek 协议）",
    },
    "doubao": {
        "id": "doubao",
        "name": "豆包 / 火山方舟 Ark",
        "protocol": "openai_compatible",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "default_model": "doubao-1-5-pro-32k-250115",
        "suggested_models": ["doubao-1-5-pro-32k-250115", "doubao-1-5-lite-32k-250115"],
        "requires_api_key": True,
        "auth_header": "Authorization",
        "description": "字节跳动火山方舟 Ark 兼容接口（可填模型名或推理接入点 Endpoint ID）",
    },
    "qwen": {
        "id": "qwen",
        "name": "通义千问 DashScope",
        "protocol": "openai_compatible",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-plus",
        "suggested_models": ["qwen-plus", "qwen-max", "qwen-turbo"],
        "requires_api_key": True,
        "auth_header": "Authorization",
        "description": "阿里云百炼 / DashScope OpenAI 兼容模式",
    },
    "anthropic": {
        "id": "anthropic",
        "name": "Anthropic Claude",
        "protocol": "anthropic_native",
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-3-5-sonnet-latest",
        "suggested_models": ["claude-3-5-sonnet-latest", "claude-3-7-sonnet-latest", "claude-3-5-haiku-latest"],
        "requires_api_key": True,
        "auth_header": "x-api-key",
        "description": "Anthropic Claude 原生 Messages 协议（x-api-key + anthropic-version）",
    },
    "zhipu": {
        "id": "zhipu",
        "name": "智谱 GLM",
        "protocol": "openai_compatible",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "default_model": "glm-4-plus",
        "suggested_models": ["glm-4-plus", "glm-4-air", "glm-4-flash"],
        "requires_api_key": True,
        "auth_header": "Authorization",
        "description": "智谱 AI 开放平台 GLM 系列模型接口",
    },
    "moonshot": {
        "id": "moonshot",
        "name": "Moonshot Kimi",
        "protocol": "openai_compatible",
        "base_url": "https://api.moonshot.cn/v1",
        "default_model": "moonshot-v1-8k",
        "suggested_models": ["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"],
        "requires_api_key": True,
        "auth_header": "Authorization",
        "description": "月之暗面 Kimi 开放平台接口",
    },
    "siliconflow": {
        "id": "siliconflow",
        "name": "硅基流动 SiliconFlow",
        "protocol": "openai_compatible",
        "base_url": "https://api.siliconflow.cn/v1",
        "default_model": "deepseek-ai/DeepSeek-V3",
        "suggested_models": [
            "deepseek-ai/DeepSeek-V3",
            "deepseek-ai/DeepSeek-R1",
            "Qwen/Qwen2.5-72B-Instruct",
        ],
        "requires_api_key": True,
        "auth_header": "Authorization",
        "description": "硅基流动推理云平台（支持 DeepSeek / Qwen 等开源权重）",
    },
    "ollama": {
        "id": "ollama",
        "name": "本地 Ollama",
        "protocol": "openai_compatible",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5:14b",
        "suggested_models": ["qwen2.5:14b", "deepseek-r1:14b", "llama3.1:8b"],
        "requires_api_key": False,
        "auth_header": "Authorization",
        "description": "局域网/本机私有化 Ollama 推理服务，可免 API Key 运行",
    },
    "custom": {
        "id": "custom",
        "name": "自定义端点 (Custom)",
        "protocol": "openai_compatible",
        "base_url": "",
        "default_model": "",
        "suggested_models": [],
        "requires_api_key": False,
        "auth_header": "Authorization",
        "supported_protocols": list(SUPPORTED_PROTOCOLS),
        "description": "任意私有网关或中转站，支持自由选择协议类型与自定义认证请求头",
    },
}


def mask_key(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return f"{s[:4]}****{s[-4:]}"


def _sanitize_error_message(msg: str, secret_key: str = "") -> str:
    cleaned = str(msg or "")
    if secret_key and len(secret_key) >= 4:
        cleaned = cleaned.replace(secret_key, "***")
    return cleaned[:220]


def normalize_protocol(protocol: Optional[str], provider: Optional[str] = None) -> str:
    """将用户或预设协议名归一化为受支持的四大标准协议之一。"""
    raw = (protocol or "").strip().lower()
    if raw:
        mapped = PROTOCOL_ALIASES.get(raw)
        if mapped:
            return mapped
        raise ValueError(f"不支持的协议类型 '{protocol}'，可选值：{list(SUPPORTED_PROTOCOLS)}")

    prov_key = (provider or "").strip().lower()
    if prov_key in PROVIDER_PRESETS:
        return str(PROVIDER_PRESETS[prov_key]["protocol"])
    if prov_key in PROTOCOL_ALIASES:
        return PROTOCOL_ALIASES[prov_key]
    return "openai_compatible"


def _validate_auth_header(auth_header: Optional[str]) -> str:
    h = (auth_header or "").strip()
    if not h:
        return ""
    if any(ch in h for ch in ("\r", "\n", ":", " ")):
        raise ValueError("自定义认证头 auth_header 不能包含空格、冒号或换行符")
    return h


def _is_dangerous_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """拦截云主机元数据（169.254.169.254 / 100.100.100.200）、链路本地、未指定地址、多播与保留网段。"""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_unspecified or ip.is_link_local or ip.is_multicast:
        return True
    if isinstance(ip, ipaddress.IPv4Address):
        # 拦截 CGNAT / 阿里云元数据网段 100.64.0.0/10 及 0.0.0.0/8
        if ip in ipaddress.ip_network("100.64.0.0/10") or ip in ipaddress.ip_network("0.0.0.0/8"):
            return True
    return False


def _is_localhost_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
        host = (parsed.hostname or "").strip().lower()
        return host in ("127.0.0.1", "localhost", "::1", "host.docker.internal", "host.containers.internal")
    except ValueError:
        return False


def _is_local_or_private_url(url: str) -> bool:
    """判定目标端点是否位于安全本机回环、容器宿主机网关或局域网私有推理机（严格排除 169.254/100.64/0.0.0.0 等元数据危险地址）。"""
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
        if parsed.scheme not in ("http", "https"):
            return False
        host = (parsed.hostname or "").strip().lower()
        if not host:
            return False
        if host in ("localhost", "127.0.0.1", "::1", "host.docker.internal", "host.containers.internal"):
            return True
        ip = ipaddress.ip_address(host)
        if _is_dangerous_ip(ip):
            return False
        return bool(ip.is_loopback or ip.is_private)
    except ValueError:
        return False


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """禁用出站 HTTP 30x 自动重定向，防止通过公网 302 跳转至内网或云元数据端点绕过 SSRF 校验。"""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"安全策略拒绝跟随上游 HTTP {code} 重定向", headers, fp)


def _validate_outbound_endpoint(endpoint: str, allow_private: bool) -> None:
    """出站请求前对目标 URL 进行协议、主机与 DNS 解析 IP 安全校验（防 SSRF / 云元数据探测）。"""
    import socket

    parsed = urllib.parse.urlparse((endpoint or "").strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError("上游大模型地址仅允许 http:// 或 https:// 协议")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("上游大模型地址缺少有效主机名")

    if host in ("localhost", "127.0.0.1", "::1", "host.docker.internal", "host.containers.internal"):
        return

    # 若字面量即为 IP，直接校验
    try:
        lit_ip = ipaddress.ip_address(host)
    except ValueError:
        lit_ip = None

    if lit_ip is not None:
        if _is_dangerous_ip(lit_ip):
            raise ValueError(f"安全门控已拦截受限保留/元数据地址: {host}")
        if (lit_ip.is_private or lit_ip.is_loopback) and not allow_private:
            raise ValueError(f"外部云端模式下禁止通过自定义地址访问内网私有 IP: {host}")
        return

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise RuntimeError(f"域名解析失败 ({host}): {exc}") from None

    for info in infos:
        addr_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(addr_str)
        except ValueError:
            continue
        if _is_dangerous_ip(ip_obj):
            raise ValueError(f"安全门控已拦截解析至保留/元数据网段的域名: {host} -> {addr_str}")
        if (ip_obj.is_private or ip_obj.is_loopback) and not allow_private:
            raise ValueError(f"安全门控已拦截解析至内网私有地址的外部域名: {host} -> {addr_str}")


def _extract_text_from_content_field(val: Any) -> str:
    if isinstance(val, str):
        return val
    if isinstance(val, list):
        parts: List[str] = []
        for item in val:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                txt = item.get("text") or item.get("content")
                if isinstance(txt, str):
                    parts.append(txt)
        return "".join(parts)
    return ""


def _extract_generic_text(body: Any) -> str:
    """通用 JSON 返回解析器：自动兼容主流大模型及自定义网关常见字段。"""
    if isinstance(body, str):
        return body.strip()
    if not isinstance(body, dict):
        return ""

    # 1) OpenAI choices
    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        c0 = choices[0]
        if isinstance(c0, dict):
            msg = c0.get("message")
            if isinstance(msg, dict):
                txt = _extract_text_from_content_field(msg.get("content"))
                if txt:
                    return txt
            if isinstance(c0.get("text"), str) and c0["text"]:
                return c0["text"]
            delta = c0.get("delta")
            if isinstance(delta, dict):
                txt = _extract_text_from_content_field(delta.get("content"))
                if txt:
                    return txt

    # 2) Gemini candidates
    candidates = body.get("candidates")
    if isinstance(candidates, list) and candidates:
        cand0 = candidates[0]
        if isinstance(cand0, dict):
            content = cand0.get("content")
            if isinstance(content, dict) and isinstance(content.get("parts"), list):
                txt = "".join(
                    str(p.get("text", ""))
                    for p in content["parts"]
                    if isinstance(p, dict) and p.get("text")
                )
                if txt:
                    return txt

    # 3) Anthropic / 通用 content
    if "content" in body:
        txt = _extract_text_from_content_field(body.get("content"))
        if txt:
            return txt

    # 4) DashScope / 火山 / 嵌套 output
    output = body.get("output")
    if isinstance(output, str) and output.strip():
        return output.strip()
    if isinstance(output, dict):
        if isinstance(output.get("text"), str) and output["text"].strip():
            return output["text"].strip()
        if isinstance(output.get("choices"), list):
            nested = _extract_generic_text({"choices": output["choices"]})
            if nested:
                return nested

    # 5) Ollama /api/generate 或简化网关字段
    for key in ("response", "text", "answer", "result"):
        v = body.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()

    # 6) 嵌套 message / data
    msg_obj = body.get("message")
    if isinstance(msg_obj, dict):
        txt = _extract_text_from_content_field(msg_obj.get("content"))
        if txt:
            return txt

    data_obj = body.get("data")
    if isinstance(data_obj, dict):
        nested = _extract_generic_text(data_obj)
        if nested:
            return nested

    return ""


class AIService:
    def __init__(self, db: Database):
        self.db = db
        self._init_table()

    def _init_table(self) -> None:
        with self.db.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_settings (
                    id INTEGER PRIMARY KEY CHECK(id = 1),
                    provider TEXT NOT NULL DEFAULT 'deepseek',
                    protocol TEXT NOT NULL DEFAULT 'openai_compatible',
                    base_url TEXT NOT NULL DEFAULT 'https://api.deepseek.com/v1',
                    model TEXT NOT NULL DEFAULT 'deepseek-chat',
                    api_key TEXT NOT NULL DEFAULT '',
                    auth_header TEXT NOT NULL DEFAULT '',
                    local_only_mode INTEGER NOT NULL DEFAULT 1,
                    updated_by TEXT NOT NULL DEFAULT 'system',
                    updated_at TEXT NOT NULL
                );
                """
            )
            # 兼容历史版本数据库：自动补充缺失列
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(ai_settings)").fetchall()}
            if "protocol" not in cols:
                conn.execute("ALTER TABLE ai_settings ADD COLUMN protocol TEXT NOT NULL DEFAULT 'openai_compatible';")
            if "auth_header" not in cols:
                conn.execute("ALTER TABLE ai_settings ADD COLUMN auth_header TEXT NOT NULL DEFAULT '';")
            if "local_only_mode" not in cols:
                conn.execute("ALTER TABLE ai_settings ADD COLUMN local_only_mode INTEGER NOT NULL DEFAULT 1;")

            cur = conn.execute("SELECT COUNT(*) AS cnt FROM ai_settings")
            if cur.fetchone()["cnt"] == 0:
                conn.execute(
                    "INSERT INTO ai_settings (id, provider, protocol, base_url, model, api_key, auth_header, local_only_mode, updated_at) VALUES (1, 'builtin_expert', 'openai_compatible', 'http://127.0.0.1:11434/v1', 'GridLoss-Local-Expert-V2', '', '', 1, ?)",
                    (utc_now_iso(),),
                )

    @staticmethod
    def list_providers() -> List[Dict[str, Any]]:
        """返回标准预设厂商清单（深拷贝轻量列表，避免外部误改全局预设）。"""
        return [dict(v) for v in PROVIDER_PRESETS.values()]

    @staticmethod
    def _requires_api_key(provider: str, base_url: str) -> bool:
        prov = (provider or "").strip().lower()
        if prov == "ollama":
            return False
        if prov == "custom" and _is_localhost_url(base_url):
            return False
        preset = PROVIDER_PRESETS.get(prov)
        if preset is not None:
            return bool(preset.get("requires_api_key", True))
        return True

    def _read_raw_settings(self) -> Dict[str, Any]:
        with self.db.connect(readonly=True) as conn:
            row = conn.execute("SELECT * FROM ai_settings WHERE id = 1").fetchone()
        data = dict(row)
        data["protocol"] = normalize_protocol(data.get("protocol"), data.get("provider"))
        data["auth_header"] = (data.get("auth_header") or "").strip()
        return data

    def get_public_config(self) -> Dict[str, Any]:
        r = self._read_raw_settings()
        raw_k = r.pop("api_key", "")
        r["has_api_key"] = bool(raw_k.strip())
        r["api_key_masked"] = mask_key(raw_k)
        r["local_only_mode"] = bool(r.get("local_only_mode", 1))
        r["requires_api_key"] = self._requires_api_key(r.get("provider", ""), r.get("base_url", ""))
        return r

    def update_config(
        self,
        provider: str,
        base_url: str,
        model: str,
        api_key: Optional[str],
        actor: str,
        protocol: Optional[str] = None,
        auth_header: Optional[str] = None,
        local_only_mode: Optional[bool] = None,
    ) -> Dict[str, Any]:
        prov_clean = (provider or "openai_compatible").strip()
        preset = PROVIDER_PRESETS.get(prov_clean.lower())

        resolved_base = (base_url or "").strip().rstrip("/")
        if not resolved_base and preset and preset.get("base_url"):
            resolved_base = str(preset["base_url"]).rstrip("/")

        resolved_model = (model or "").strip()
        if not resolved_model and preset and preset.get("default_model"):
            resolved_model = str(preset["default_model"])

        if not resolved_base.startswith(("http://", "https://")):
            raise ValueError("Base URL 必须以 http:// 或 https:// 开头")
        if not resolved_model:
            raise ValueError("模型名称不能为空")

        resolved_protocol = normalize_protocol(protocol, prov_clean)
        if auth_header is not None:
            resolved_auth_header = _validate_auth_header(auth_header)
        else:
            # 未显式传 auth_header 时，依据预设或清空让协议路由器按标准默认头发送
            resolved_auth_header = str(preset.get("auth_header", "")) if preset else ""

        now_s = utc_now_iso()
        key_updated = bool(api_key is not None and api_key.strip() != "")
        cur_row = self._read_raw_settings()
        local_only_val = int(bool(cur_row.get("local_only_mode", 1))) if local_only_mode is None else int(bool(local_only_mode))
        with self.db.connect() as conn:
            if key_updated:
                conn.execute(
                    """
                    UPDATE ai_settings
                    SET provider = ?, protocol = ?, base_url = ?, model = ?, api_key = ?, auth_header = ?, local_only_mode = ?, updated_by = ?, updated_at = ?
                    WHERE id = 1
                    """,
                    (prov_clean, resolved_protocol, resolved_base, resolved_model, api_key.strip(), resolved_auth_header, local_only_val, actor, now_s),
                )
            else:
                conn.execute(
                    """
                    UPDATE ai_settings
                    SET provider = ?, protocol = ?, base_url = ?, model = ?, auth_header = ?, local_only_mode = ?, updated_by = ?, updated_at = ?
                    WHERE id = 1
                    """,
                    (prov_clean, resolved_protocol, resolved_base, resolved_model, resolved_auth_header, local_only_val, actor, now_s),
                )
        self.db.log_audit(
            actor,
            "AI_CONFIG_UPDATE",
            target=prov_clean,
            detail={
                "protocol": resolved_protocol,
                "base_url": resolved_base,
                "model": resolved_model,
                "auth_header": resolved_auth_header,
                "key_updated": key_updated,
            },
        )
        return self.get_public_config()

    def clear_api_key(self, actor: str) -> Dict[str, Any]:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE ai_settings SET api_key = '', updated_by = ?, updated_at = ? WHERE id = 1",
                (actor, utc_now_iso()),
            )
        self.db.log_audit(actor, "AI_KEY_CLEAR", target="ai_settings")
        return self.get_public_config()

    @staticmethod
    def _build_protocol_request(
        protocol: str,
        base_url: str,
        model: str,
        api_key: str,
        system_prompt: str,
        user_prompt: str,
        auth_header: Optional[str] = None,
    ) -> Tuple[str, Dict[str, str], Dict[str, Any]]:
        """按标准协议构造 (endpoint, headers, payload_dict)。"""
        proto = normalize_protocol(protocol)
        base = (base_url or "").strip().rstrip("/")
        if not base.startswith(("http://", "https://")):
            raise ValueError("Base URL 必须以 http:// 或 https:// 开头")

        custom_hdr = _validate_auth_header(auth_header)
        key = (api_key or "").strip()
        headers: Dict[str, str] = {"Content-Type": "application/json"}

        if proto == "openai_compatible":
            endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
            if key:
                if custom_hdr and custom_hdr.lower() != "authorization":
                    headers[custom_hdr] = key
                else:
                    headers["Authorization"] = key if key.lower().startswith("bearer ") else f"Bearer {key}"
            payload: Dict[str, Any] = {
                "model": model,
                "temperature": 0.3,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            return endpoint, headers, payload

        if proto == "gemini_native":
            if any(ch in model for ch in ("?", "#", "\\", " ")) or ".." in model:
                raise ValueError("Gemini 模型名称包含非法路径或查询字符")
            if ":generateContent" in base:
                endpoint = base
            else:
                raw_path = model if model.startswith("models/") else f"models/{model}"
                safe_path = "/".join(urllib.parse.quote(seg, safe=".-_:") for seg in raw_path.split("/") if seg)
                endpoint = f"{base}/{safe_path}:generateContent"
            if key:
                hdr_name = custom_hdr or "x-goog-api-key"
                headers[hdr_name] = key
            payload = {
                "systemInstruction": {
                    "parts": [{"text": system_prompt}],
                },
                "contents": [
                    {
                        "role": "user",
                        "parts": [{"text": user_prompt}],
                    }
                ],
                "generationConfig": {
                    "temperature": 0.3,
                },
            }
            return endpoint, headers, payload

        if proto == "anthropic_native":
            endpoint = base if base.endswith("/messages") else f"{base}/messages"
            headers["anthropic-version"] = "2023-06-01"
            if key:
                hdr_name = custom_hdr or "x-api-key"
                headers[hdr_name] = key
            payload = {
                "model": model,
                "max_tokens": 2048,
                "temperature": 0.3,
                "system": system_prompt,
                "messages": [
                    {"role": "user", "content": user_prompt},
                ],
            }
            return endpoint, headers, payload

        # custom_http：兼容任意自定义网关
        endpoint = base
        if key:
            if not custom_hdr or custom_hdr.lower() == "authorization":
                headers["Authorization"] = key if key.lower().startswith("bearer ") else f"Bearer {key}"
            else:
                headers[custom_hdr] = key
        payload = {
            "model": model,
            "temperature": 0.3,
            "system": system_prompt,
            "prompt": user_prompt,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        return endpoint, headers, payload

    @staticmethod
    def _extract_protocol_response(protocol: str, body: Any) -> str:
        proto = normalize_protocol(protocol)
        if proto == "openai_compatible" and isinstance(body, dict):
            choices = body.get("choices")
            if isinstance(choices, list) and choices:
                c0 = choices[0]
                if isinstance(c0, dict):
                    msg = c0.get("message")
                    if isinstance(msg, dict):
                        txt = _extract_text_from_content_field(msg.get("content"))
                        if txt:
                            return txt
                    if isinstance(c0.get("text"), str) and c0["text"]:
                        return c0["text"]
        elif proto == "gemini_native" and isinstance(body, dict):
            candidates = body.get("candidates")
            if isinstance(candidates, list) and candidates:
                cand0 = candidates[0]
                if isinstance(cand0, dict):
                    parts = (cand0.get("content") or {}).get("parts") or []
                    txt = "".join(
                        str(p.get("text", ""))
                        for p in parts
                        if isinstance(p, dict) and p.get("text")
                    )
                    if txt:
                        return txt
        elif proto == "anthropic_native" and isinstance(body, dict):
            txt = _extract_text_from_content_field(body.get("content"))
            if txt:
                return txt

        # 兜底走通用多格式提取器（涵盖 custom_http 以及响应变体）
        txt = _extract_generic_text(body)
        if txt:
            return txt
        raise ValueError(f"未能从 {proto} 响应体中提取有效文本内容")

    def _dispatch_llm_request(
        self,
        protocol: str,
        base_url: str,
        model: str,
        api_key: str,
        system_prompt: str,
        user_prompt: str,
        auth_header: Optional[str] = None,
        timeout: float = 25.0,
        allow_private: bool = False,
    ) -> str:
        """统一多协议大模型请求路由器：构造请求、执行 SSRF 安全校验、发起禁用重定向的 HTTP 调用并解析回复。"""
        endpoint, headers, payload_dict = self._build_protocol_request(
            protocol=protocol,
            base_url=base_url,
            model=model,
            api_key=api_key,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            auth_header=auth_header,
        )
        _validate_outbound_endpoint(endpoint, allow_private=allow_private)
        raw_payload = json.dumps(payload_dict, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=raw_payload,
            headers=headers,
            method="POST",
        )
        opener = urllib.request.build_opener(_NoRedirectHandler)
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw_text = resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
        except ValueError:
            raise
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read(512).decode("utf-8", errors="replace")[:180]
            except Exception:
                pass
            raise RuntimeError(
                _sanitize_error_message(f"HTTP {exc.code} {exc.reason}: {err_body}", api_key)
            ) from None
        except Exception as exc:
            raise RuntimeError(_sanitize_error_message(str(exc), api_key)) from None

        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            raise RuntimeError("上游大模型返回了非 JSON 响应体") from None

        return self._extract_protocol_response(protocol, parsed)

    def _resolve_runtime_params(
        self,
        override_provider: Optional[str] = None,
        override_protocol: Optional[str] = None,
        override_base: Optional[str] = None,
        override_model: Optional[str] = None,
        override_key: Optional[str] = None,
        override_auth_header: Optional[str] = None,
        override_local_only: Optional[bool] = None,
    ) -> Dict[str, Any]:
        row = self._read_raw_settings()
        provider = (override_provider or "").strip() or row["provider"]
        preset = PROVIDER_PRESETS.get(provider.lower())

        # 若临时切换了厂商且未显式给 base_url/model，则使用该厂商预设而非旧库配置
        provider_changed = bool(override_provider and override_provider.strip().lower() != row["provider"].lower())

        if override_protocol is not None and str(override_protocol).strip() != "":
            protocol = normalize_protocol(override_protocol, provider)
        elif provider_changed and preset:
            protocol = normalize_protocol(preset["protocol"], provider)
        else:
            protocol = normalize_protocol(row.get("protocol"), provider)

        saved_base = row["base_url"].rstrip("/")
        preset_base = str(preset["base_url"]).rstrip("/") if (preset and preset.get("base_url")) else ""
        clean_override_base = (override_base or "").strip().rstrip("/")
        if clean_override_base:
            base_url = clean_override_base
        elif provider_changed and preset_base:
            base_url = preset_base
        else:
            base_url = saved_base

        # 防存储密钥外带窃取：若调用方覆盖了自定义 base_url（与库内保存地址不同），禁止自动附带库内已存 api_key
        base_overridden_to_untrusted = bool(clean_override_base and clean_override_base != saved_base)

        model = (override_model or "").strip()
        if not model:
            if provider_changed and preset and preset.get("default_model"):
                model = str(preset["default_model"])
            else:
                model = row["model"]

        api_key = (override_key or "").strip()
        if not api_key and not provider_changed:
            if base_overridden_to_untrusted and row["api_key"].strip():
                raise ValueError("出于密钥防泄漏安全保护，临时更改 Base URL 时必须同时提供对应的 API Key，禁止携带系统已存密钥发往未知地址")
            api_key = row["api_key"].strip()

        if override_auth_header is not None:
            auth_header = _validate_auth_header(override_auth_header)
        elif provider_changed and preset:
            auth_header = str(preset.get("auth_header", ""))
        else:
            auth_header = (row.get("auth_header") or "").strip()

        local_only_val = bool(row.get("local_only_mode", 1)) if override_local_only is None else bool(override_local_only)

        return {
            "provider": provider,
            "protocol": protocol,
            "base_url": base_url,
            "model": model,
            "api_key": api_key,
            "auth_header": auth_header,
            "local_only_mode": local_only_val,
        }

    def _rule_based_expert_report(self, context: Dict[str, Any], question: str) -> str:
        ctx = context if isinstance(context, dict) else {}
        meter_sim = ctx.get("meter_sim") if isinstance(ctx.get("meter_sim"), dict) else {}
        latest_ds = ctx.get("latest_dataset") if isinstance(ctx.get("latest_dataset"), dict) else {}
        ds_sum = latest_ds.get("summary") if isinstance(latest_ds.get("summary"), dict) else {}
        area = (
            ctx.get("area_id")
            or ctx.get("area")
            or latest_ds.get("area_id")
            or (meter_sim.get("meter") or {}).get("area")
            or "目标台区"
        )
        err_pct = ctx.get(
            "coarse_p95_err_pct",
            ctx.get(
                "coarse_uncomp_err_pct",
                ds_sum.get("coarse_p95_err_pct", meter_sim.get("coarse_uncomp_err_pct", 0.0)),
            ),
        )
        save_a = ctx.get(
            "mode_a_point_saving_pct",
            ds_sum.get("mode_a_point_saving_pct", (meter_sim.get("modes") or {}).get("mode_a", {}).get("saving_pct", 67.03)),
        )
        save_b = ctx.get(
            "mode_b_point_saving_pct",
            ds_sum.get("mode_b_point_saving_pct", (meter_sim.get("modes") or {}).get("mode_b", {}).get("saving_pct", 86.46)),
        )
        lines = [
            f"【内置配网计量专家引擎诊断 · {area}】",
            f"1. 关注问题：{question or '台区线损降频策略与异常风险综合研判'}",
            f"2. 误差与通道诊断：当前观测对象在未补偿粗档下的代表误差为 {err_pct}%。依据中心窗块平均精确恒等式（式 10b），日间内部区间能量严格守恒，误差完全由 00:00 与 24:00 日界半窗前后功率不对称引起。",
            "3. 降频配置建议：",
            f"   - 若为存量零改规约台区，建议在 TTU 边侧启用 Mode A（精确日界残差闭环），预计净省上报点数约 {save_a}% 且 100% 满足单日误差上限；",
            f"   - 若支持轻量扩展字段（每户每日 +6 B），强烈推荐 Mode B（零点单标量配平），净省约 {save_b}% 且单日求积误差归零。",
            "4. 线损防误报治理：务必通过边端四维对称契约网关锁定供售双侧同用无偏置复合梯形算子与零相位对齐，并在云侧叠加 3 日 Telescoping 累计检验剥离跨日转移假异常。",
            "（提示：当前为内置确定性专家引擎输出；在右上角「系统设置 → AI 模型」填入 OpenAI / Gemini / DeepSeek / 豆包 / 通义千问 / Claude 等任意协议 API Key 并取消纯本地隐私锁后，即可实时调用外部大模型开展深度自然语言诊断。）",
        ]
        return "\n".join(lines)

    def test_connection(
        self,
        actor: str,
        override_provider: Optional[str] = None,
        override_protocol: Optional[str] = None,
        override_base: Optional[str] = None,
        override_model: Optional[str] = None,
        override_key: Optional[str] = None,
        override_auth_header: Optional[str] = None,
        override_local_only: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """安全探活测试：绝不泄露明文 Key；未配 Key 时明确提示离线专家规则引擎模式。"""
        params = self._resolve_runtime_params(
            override_provider=override_provider,
            override_protocol=override_protocol,
            override_base=override_base,
            override_model=override_model,
            override_key=override_key,
            override_auth_header=override_auth_header,
            override_local_only=override_local_only,
        )
        provider = params["provider"]
        protocol = params["protocol"]
        base_url = params["base_url"]
        model = params["model"]
        api_key = params["api_key"]
        auth_header = params["auth_header"]

        if bool(params.get("local_only_mode", True)) and not _is_local_or_private_url(base_url):
            self.db.log_audit(actor, "AI_CONN_TEST", target=f"{provider}:{model}", status="LOCAL_ONLY_BLOCKED", detail={"base_url": base_url})
            return {
                "connected": False,
                "mode": "local_only_blocked",
                "provider": provider,
                "protocol": protocol,
                "base_url": base_url,
                "model": model,
                "has_api_key": bool(api_key),
                "api_key_masked": mask_key(api_key),
                "latency_ms": 0.0,
                "message": "纯本地隐私锁已启用：已阻止访问外部云端端点，保障台区数据零出域。请改用本地 Ollama/vLLM (127.0.0.1) 或在设置中手动取消隐私锁。",
            }

        if provider.lower() == "builtin_expert" or (not api_key and self._requires_api_key(provider, base_url)):
            self.db.log_audit(
                actor,
                "AI_CONN_TEST",
                target=f"{provider}:{model}",
                status="OFFLINE_BUILTIN",
                detail={"protocol": protocol, "reason": "no_api_key"},
            )
            return {
                "connected": False,
                "mode": "builtin_expert",
                "provider": provider,
                "protocol": protocol,
                "base_url": base_url,
                "model": model,
                "has_api_key": False,
                "api_key_masked": "",
                "latency_ms": 0.0,
                "message": "当前未配置外部 API Key，系统正运行于离线内置电力计量专家规则引擎模式（完全可用）。如需接入外部大模型，请填入 API Key 后再试。",
            }

        t0 = time.perf_counter()
        try:
            reply = self._dispatch_llm_request(
                protocol=protocol,
                base_url=base_url,
                model=model,
                api_key=api_key,
                system_prompt="你是连接探活助手，仅回复 OK。",
                user_prompt="连通性探活测试，请简短回复 OK。",
                auth_header=auth_header,
                timeout=12.0,
                allow_private=bool(params.get("local_only_mode", True)) or _is_localhost_url(base_url),
            )
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self.db.log_audit(
                actor,
                "AI_CONN_TEST",
                target=f"{provider}:{model}",
                status="OK",
                detail={"protocol": protocol, "latency_ms": latency_ms},
            )
            return {
                "connected": True,
                "mode": "external_llm",
                "provider": provider,
                "protocol": protocol,
                "base_url": base_url,
                "model": model,
                "has_api_key": bool(api_key),
                "api_key_masked": mask_key(api_key),
                "latency_ms": latency_ms,
                "reply_preview": reply[:80],
                "message": f"外部大模型连通性测试通过（{protocol}，耗时 {latency_ms} ms）",
            }
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            safe_err = _sanitize_error_message(str(exc), api_key)
            self.db.log_audit(
                actor,
                "AI_CONN_TEST",
                target=f"{provider}:{model}",
                status="ERROR",
                detail={"protocol": protocol, "latency_ms": latency_ms, "error": safe_err},
            )
            return {
                "connected": False,
                "mode": "fallback_after_error",
                "provider": provider,
                "protocol": protocol,
                "base_url": base_url,
                "model": model,
                "has_api_key": bool(api_key),
                "api_key_masked": mask_key(api_key),
                "latency_ms": latency_ms,
                "error": safe_err,
                "message": f"外部大模型探活失败（{safe_err}），实际诊断时将自动安全回退至离线内置专家规则引擎。",
            }

    def analyze(
        self,
        context: Dict[str, Any],
        question: str,
        actor: str,
        override_key: Optional[str] = None,
        override_base: Optional[str] = None,
        override_model: Optional[str] = None,
        override_protocol: Optional[str] = None,
        override_auth_header: Optional[str] = None,
        override_provider: Optional[str] = None,
        override_local_only: Optional[bool] = None,
    ) -> Dict[str, Any]:
        params = self._resolve_runtime_params(
            override_provider=override_provider,
            override_protocol=override_protocol,
            override_base=override_base,
            override_model=override_model,
            override_key=override_key,
            override_auth_header=override_auth_header,
            override_local_only=override_local_only,
        )
        provider = params["provider"]
        protocol = params["protocol"]
        base_url = params["base_url"]
        model = params["model"]
        api_key = params["api_key"]
        auth_header = params["auth_header"]

        if provider.lower() == "builtin_expert" or (not api_key and self._requires_api_key(provider, base_url)):
            report = self._rule_based_expert_report(context, question)
            self.db.log_audit(actor, "AI_ANALYZE", target="builtin_expert", detail={"question": question[:80]})
            return {
                "mode": "builtin_expert",
                "provider": "builtin_expert",
                "protocol": "rule_engine",
                "model": "GridLoss-Expert-Rules-V1",
                "local_only_guarded": bool(params.get("local_only_mode", True)),
                "report": report,
            }

        if bool(params.get("local_only_mode", True)) and not _is_local_or_private_url(base_url):
            report = self._rule_based_expert_report(context, question)
            self.db.log_audit(actor, "AI_ANALYZE", target="local_only_guard", status="OK", detail={"blocked_url": base_url})
            return {
                "mode": "builtin_expert_local_only",
                "provider": "builtin_expert",
                "protocol": "local_rule_engine",
                "model": "GridLoss-Local-Expert-V2",
                "local_only_guarded": True,
                "warning": "纯本地隐私锁生效中，已自动拦截云端外发并在本机完成专家诊断（零数据上传云端）。",
                "report": report,
            }

        system_prompt = (
            "你是资深电力配电网同期线损计量与边缘计算专家，熟悉 DL/T 686-2018、DL/T 698.45 协议、"
            "中心窗块平均求积日界半窗误差恒等式（式10b）及跨日 Telescoping 抵消原理。"
            "请严格基于用户提供的结构化实测数据，输出结论先行、简明专业的中文诊断报告与可执行运维建议，严禁编造数据。"
        )
        user_prompt = (
            f"用户提问：{question or '请对以下台区计量与降频实测数据给出专业诊断与工程配置建议。'}\n\n"
            f"实测上下文数据：\n{json.dumps(context, ensure_ascii=False, indent=2)}"
        )

        try:
            content = self._dispatch_llm_request(
                protocol=protocol,
                base_url=base_url,
                model=model,
                api_key=api_key,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                auth_header=auth_header,
                timeout=25.0,
                allow_private=bool(params.get("local_only_mode", True)) or _is_localhost_url(base_url),
            )
            self.db.log_audit(
                actor,
                "AI_ANALYZE",
                target=model,
                status="OK",
                detail={"provider": provider, "protocol": protocol, "base_url": base_url},
            )
            return {
                "mode": "external_llm",
                "provider": provider,
                "protocol": protocol,
                "model": model,
                "report": content,
            }
        except Exception as exc:
            safe_err = _sanitize_error_message(str(exc), api_key)
            fallback = self._rule_based_expert_report(context, question)
            self.db.log_audit(
                actor,
                "AI_ANALYZE",
                target=model,
                status="FALLBACK",
                detail={"provider": provider, "protocol": protocol, "error": safe_err[:180]},
            )
            return {
                "mode": "fallback_after_error",
                "provider": provider,
                "protocol": protocol,
                "model": model,
                "warning": f"外部接口调用失败（{safe_err[:120]}），已自动回退至内置专家引擎。",
                "report": fallback,
            }
