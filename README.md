# 低压台区线损双侧对称计量与边界感知自适应降频技术方案

> 面向高比例分布式光伏接入的新型配电网同期线损精益治理体系：集 **实测基准验证（V1–V4）**、**台区融合终端（TTU）轻量化边端 SDK**、**V2 模块化企业级 Web 审计平台**、**正式工程技术解决方案** 与 **知识产权交付包** 于一体。

---

## 一、项目背景与核心技术创新

在高比例户用光伏与电动汽车充电负荷并网背景下，传统 15 min 全量上报的台区同期线损治理面临四重工程矛盾：
1. **通信开销与日间盲回退矛盾**：传统全天波动触发策略（如原 E8）在光伏云遮波动时极易误触发回退，导致产消者净省流仅个位数；
2. **供售双侧不对称导致的假高损**：总表与户表求积算子（如左矩形 vs 梯形）、相位对齐或冻结边界不一致，会直接引入超过 1 pp 的系统性假线损；
3. **跨日边界能量转移引发的误报雪崩**：单日静态告警无法识别 00:00 / 24:00 跨日半窗能量转移，引发大量无效现场稽查工单；
4. **小户数台区置信带失配**：静态留一法（LOAO）阈值难以适应小户数或异质光伏台区，造成覆盖率显著下降。

### 六大核心技术创新

1. **端-边-云三层双侧对称计量架构**：确立 **Level-0 电能寄存器日差优先 + Level-1 边界感知功率曲线兜底** 的分级数据通路，并由 TTU 边端统一执行压缩、配平与对称性把关。
2. **边界感知自适应降频（Mode A / Mode B / Mode C）**：基于中心窗块平均求积日界半窗精确误差恒等式（式 10b），证明日间内部区间能量严格守恒、误差完全由 `00:00` 与 `24:00` 边界半窗不对称决定，彻底根除日间光伏波动误触发：
   - **Mode A（式 10b 精确日界残差闭环）**：零协议改造兼容存量表计，仅在精确日界残差超限时回补，100% 满足单日误差上限且零误触发；
   - **Mode B（零点 +6 B 单标量配平）**：每户每日仅附加 6 字节边界标量，120 min 粗档即可实现单日求积误差严格归零；
   - **Mode C（零滞后无缝变步长加密）**：仅对日界邻域保持 15 min 加密、日间自动降频至 60/120 min，零跨日滞后且误差归零。
3. **跨日 Telescoping 严格抵消机制**：相邻日界半窗误差符号严格相反，多日累计自动逐日相消，天然区分“跨日能量转移假异常”与“真实持续高损/窃电”。
4. **边端四维对称契约网关**：在边端强制核验供/售双侧的**求积算子、相位偏移、边界处理、采样步长**四维一致性，发现破坏契约立即拦截并强制回退至 15 min 对称对齐。
5. **台区聚合级 Top-K 协同补点**：利用多户日界误差正负对冲效应，仅对边际贡献最大的极少数用户执行定向回采，即可将台区聚合级误差严格压至目标红线内。
6. **自适应动态置信带与二级分流器**：结合台区有效户数与日界误差自标定构建动态置信带，并叠加 3 日 Telescoping 累计检验完成真/假异常二级分流。

### 已实测验证核心指标（中德双底库全量回放）

数据底座：**中国 15 台区有效受电 197,239 户-日**（后半期严格时间留出 ≥ `2025-11-29`：普通用户 45,781、产消者 69,257） + **德国 OPSD 9 块实测表完整表 6,466 表-日**（详见 [verification_summary.md](01_verification/verification_summary.md) 与 [verification_results.json](01_verification/verification_results.json)）。

| 验证维度 | 对比项 / 策略 | 核心实测结果 | 工程增益结论 |
| --- | --- | --- | --- |
| **V1 降频省流（δ=2%）** | **Mode A-60**（普通 / 产消） | 名义点数净省 **67.03%** / **67.03%**；误触发 **0.0%**；最大误差 ≤ `1.9999%` | 较原 E8 产消者净省（4.8%）提升 **+62.23 pp**，存量零改规约 |
| **V1 降频省流（δ=2%）** | **Mode B-120**（零点 +6 B） | 名义点数净省 **86.46%**；DL/T 698.45 全字段字节净省 **86.95%**；误差 **0.0%** | 仅增 6 B/户·日即实现极高省流与单日求积严格零误差 |
| **V1 降频省流（δ=2%）** | **Mode C-120/15**（变步长） | 名义点数净省 **79.17%**；DL/T 698.45 字节净省 **78.84%**；误差 **0.0%** | 无需等待次日窗口，零滞后且单日求积严格零误差 |
| **V2 跨日抵消** | 60 min 中心窗累计误差 P95 | 1 日 `0.4982%` → 3 日 `0.1621%` → 7 日 `0.0767%` → 30 日 **`0.0240%`** | 30 日累计误差衰减至单日的 `4.81%` |
| **V2 二级分流** | 1,000 组真/假异常对照 | 假异常误报率 **`99.9%` → `0.1%`**；真实持续窃电检出率 **`100.0%`** | 误报削减 **99.9%**，零漏报真实高损 |
| **V3 对称契约** | λ=5%, 60 min 线损偏差 P95 | 非对称 **`1.1394 pp`** → 对称梯形 **`0.0094 pp`** → Mode B **`2.776e-14 pp`** | 彻底消除算子/相位不对称引起的系统性假线损 |
| **V3 聚合协同** | 台区目标误差 ≤ 0.2% Top-K | 仅回采 **`0.681%`** 户-日，全网名义点数净省 **`74.32%`** | 台区最大误差严格锁定 ≤ `0.1999%` |
| **V4 动态置信带** | 小户数台区样本外覆盖（λ=5%） | 中国最差小台区 T007 **`77.0%` → `100.0%`**（整体 `94.63%` → `99.42%`）；德国 T02 `67.75%` → `94.31%` | 解决小户数台区静态阈值严重欠覆盖痛点 |

---

## 二、仓库目录结构与 V2 模块化后端架构

### 仓库目录树

```text
taqu-line-loss-solution/
├── README.md                                 # 仓库说明、架构总览、API 速查与维护手册
├── 00_目录说明与启动指南.md                   # V2 交付目录清单与一键启动指南
├── requirements.txt                          # Python 运行与构建依赖清单
├── .gitignore                                # Git 忽略规范（隔离密钥、DB、大缓存）
├── 01_verification/                          # 实测验证与行业规约基准（V1–V4）
│   ├── run_solution_verification.py          # V1–V4 全量复现验证脚本（依赖本地 data_cache/）
│   ├── industry_benchmarks.json              # DL/T 686 / DL/T 698.45 电力规约开销基准
│   ├── verification_results.json             # 全量实测结构化结果底库
│   ├── verification_summary.md               # V1–V4 实测对比汇总报告
│   └── figures/                              # 4 张实测对比高清图（fig_v1 ~ fig_v4）
├── 02_prototype/                             # 边端 SDK + V2 模块化审计平台 + 测试套件
│   ├── sdk/
│   │   └── boundary_meter_sdk.py             # TTU 边端核心 SDK（Mode A/B/C、对称网关、Top-K、二级分流）
│   ├── backend/                              # V2 模块化 Flask 后端服务包
│   │   ├── __init__.py                       # create_app() 应用工厂、蓝图装配、安全响应头与兼容路由
│   │   ├── config.py                         # 统一配置、高熵本地密钥持久化（.secret_key）与上传白名单
│   │   ├── db.py                             # SQLite WAL 存储层（users/sessions/api_keys/datasets/audit_logs）
│   │   ├── auth.py                           # PBKDF2 密码哈希、Bearer Token、RBAC 角色与 X-API-Key 双轨鉴权
│   │   ├── ingestion.py                      # CSV/XLSX/JSON 安全解析、防路径穿越、NaN 门控与批量 SDK 审计
│   │   ├── analytics.py                      # 实时仿真引擎与 2D/3D 立体图表结构化数据计算
│   │   ├── ai_service.py                     # 外部 OpenAI-Compatible 大模型配置脱敏管理与离线专家规则降级
│   │   └── routes/                           # 标准化 /api/v1/* REST 蓝图
│   │       ├── auth_bp.py                    # /api/v1/auth/*   登录、用户管理、RBAC 与 API Key 生命周期
│   │       ├── ingest_bp.py                  # /api/v1/ingest/* 模板下载、文件上传、Webhook 推送与数据集管理
│   │       ├── audit_bp.py                   # /api/v1/audit/*  健康检查、总览、3D 图表、三大仿真器与审计日志
│   │       └── ai_bp.py                      # /api/v1/ai/*     大模型参数配置、Key 清除与智能诊断
│   ├── app/
│   │   ├── server.py                         # V2 平台启动入口（默认 127.0.0.1:5058）
│   │   ├── demo_dataset.json                 # 内置轻量化实测抽样底库（无需大缓存即可运行）
│   │   └── templates/index.html              # Web 交互控制台前端页面
│   ├── tests/
│   │   ├── test_sdk.py                       # 边端 SDK 单元测试 + 200 户 TTU 资源/时延性能基准
│   │   └── test_backend_full.py              # V2 后端全链路集成测试（鉴权、RBAC、上传、Webhook、AI、3D）
│   ├── data_prep.py                          # 抽样底库构建脚本
│   └── build_standalone_ui.py                # 离线单文件 HTML（台区线损审计平台_双击即开.html）打包脚本
├── 03_solution_doc/                          # 正式工程技术解决方案（Markdown + DOCX + 架构图）
└── 04_ip_package/                            # 发明专利交底书、现有技术检索、软著说明书与专利附图
```

### V2 模块化后端架构图

```mermaid
flowchart TB
    subgraph Clients["前端与外部接入层"]
        UI["Web 审计控制台 / 离线单文件 HTML"]
        TTU["TTU 边缘终端 / 用采前置机"]
    end

    subgraph Entry["应用入口与路由层 (02_prototype/app/server.py & backend/routes)"]
        App["Flask App Factory (backend/__init__.py)"]
        R_Auth["auth_bp (/api/v1/auth/*)"]
        R_Ingest["ingest_bp (/api/v1/ingest/*)"]
        R_Audit["audit_bp (/api/v1/audit/*)"]
        R_AI["ai_bp (/api/v1/ai/*)"]
        R_Legacy["Legacy Compat (/api/*)"]
    end

    subgraph Core["业务服务与算法内核 (backend/* & sdk/*)"]
        Auth["auth.py<br/>Bearer Token / RBAC / X-API-Key"]
        Ingest["ingestion.py<br/>CSV·XLSX·JSON 解析 & NaN 门控"]
        Analytics["analytics.py<br/>仿真器 & 3D 立体图表引擎"]
        AI["ai_service.py<br/>OpenAI-Compatible & 内置专家降级"]
        SDK["sdk/boundary_meter_sdk.py<br/>Mode A/B/C · 四维契约 · Top-K · 二级分流"]
        Cfg["config.py<br/>环境变量 · .secret_key · 白名单"]
    end

    subgraph Storage["持久化与底库层"]
        DB[("SQLite WAL (db.py)<br/>users / sessions / api_keys<br/>datasets / audit_logs / ai_settings")]
        Assets["静态实测底库<br/>demo_dataset.json<br/>verification_results.json<br/>industry_benchmarks.json"]
        LLM["外部大模型 API<br/>(DeepSeek / OpenAI / 通义千问等)"]
    end

    UI -->|Cookie / Bearer Token| App
    TTU -->|X-API-Key Webhook| App
    App --> R_Auth & R_Ingest & R_Audit & R_AI & R_Legacy

    R_Auth --> Auth
    R_Ingest --> Auth & Ingest
    R_Audit --> Auth & Analytics
    R_AI --> Auth & AI
    R_Legacy --> Analytics

    Ingest --> SDK
    Analytics --> SDK & Assets
    Auth --> DB
    Ingest --> DB
    AI --> DB
    AI -.->|已配置 Key 时| LLM
    Cfg -.-> App & DB & Auth
```

---

## 三、快速启动指南

### 方式一：离线单文件版（零配置，双击即开）

交付包根目录提供自包含离线网页 **`台区线损审计平台_双击即开.html`**（源码仓库中可执行 `python 02_prototype/build_standalone_ui.py` 生成/刷新）：
- 双击即可在任意现代浏览器（Chrome / Edge / Safari）中直接打开；
- 内置真实实测结果与等价前端仿真内核，无需安装 Python 或启动后端，即可交互体验核心总览、单户 Mode A/B/C 仿真、四维对称契约故障注入与动态置信带二级分流。

### 方式二：启动完整 V2 Python 后端服务

1. **安装依赖**（推荐 Python 3.10+）：

```bash
pip install -r requirements.txt
```

2. **启动服务**：
   - **Windows 快捷方式**：直接双击交付包根目录的 **`启动Python后端审计平台.bat`**；
   - **命令行启动**：

```bash
python 02_prototype/app/server.py
```

启动后访问 **`http://127.0.0.1:5058`**。

### 默认初始账号与安全部署提示

- **默认初始演示管理员**：`admin` / `GridLoss@2026`（仅在首次建库且 `users` 表为空时自动引导创建）。
- **常用环境变量配置**（均可在启动前通过环境变量覆盖）：

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `GRIDLOSS_HOST` | `127.0.0.1` | 后端监听地址（Docker/局域网部署设为 `0.0.0.0`） |
| `GRIDLOSS_PORT` | `5058`（Docker 容器默认 `5050`） | 后端监听端口（本地直跑默认 `5058`，`Dockerfile`/`docker-compose.yml` 默认 `5050`） |
| `GRIDLOSS_SECRET_KEY` | 自动生成至 `runtime_data/.secret_key` | Flask 会话签名密钥（建议 ≥ 32 字符高熵随机串） |
| `GRIDLOSS_ADMIN_USER` | `admin` | 首次初始化的管理员用户名 |
| `GRIDLOSS_ADMIN_PASS` | `GridLoss@2026` | 首次初始化的管理员口令 |
| `GRIDLOSS_SESSION_TTL_HOURS` | `24` | 登录会话令牌有效期（小时） |
| `GRIDLOSS_MAX_UPLOAD_MB` | `20` | 单次文件上传体积上限（MB） |
| `GRIDLOSS_THREADS` | `16` | Waitress 生产服务器并发工作线程数 |
| `GRIDLOSS_RATE_LIMIT_ENABLED` | `1` | 分层令牌桶限流保护开关（`1` 开启 / `0` 关闭） |
| `GRIDLOSS_RATE_LIMIT_SCALE` | `1.0` | 全局限流配额缩放倍率 |
| `GRIDLOSS_MAX_HEAVY_INFLIGHT` | `16` | 重计算接口（上传解析 / AI 诊断）最大并发背压槽位 |
| `GRIDLOSS_HEAVY_ACQUIRE_TIMEOUT` | `0.05` | 背压槽位等待超时秒数（超限快速返回 HTTP 503） |
| `GRIDLOSS_WORKER_POOL_SIZE` | `8` | 后台有界线程池最大工作线程数 |
| `GRIDLOSS_TRUST_PROXY` | `0` | 仅在受信任反向代理后设为 `1` 以解析 `X-Forwarded-For` |

> **安全提示**：
> 1. 面向局域网或生产环境部署前，请务必通过 `GRIDLOSS_ADMIN_PASS` 指定强口令，或首次登录后立即调用 `/api/v1/auth/change-password` 修改默认密码；
> 2. 运行期生成的 `02_prototype/runtime_data/`（包含 `.secret_key`、SQLite 数据库 `gridloss_platform.db` 与上传缓存）已被 `.gitignore` 严格隔离，严禁提交至 Git 仓库；
> 3. 生产环境建议配合 Nginx/HTTPS 反向代理及内网防火墙策略使用。

---

## 四、REST API v1 接口速查表

所有受保护接口支持两种鉴权方式：
- **用户会话**：`Authorization: Bearer <token>` 或登录后自动下发的 `HttpOnly` Cookie (`gridloss_token`)；
- **外部系统接入**：`X-API-Key: <raw_api_key>`（显式携带 `X-API-Key` 且无 `Bearer` 头时严格独立校验，不回退至浏览器 Cookie）。

### 1. 认证、用户与 API Key 管理（`/api/v1/auth/*`）

| 方法 | 路径 | 权限要求 | 说明 |
| --- | --- | --- | --- |
| `POST` | `/api/v1/auth/register` | 公开 | 自助注册新账号（强制默认分配只读 `viewer` 角色防越权）并自动登录 |
| `POST` | `/api/v1/auth/login` | 公开 | 账号密码登录，返回 `token` 并写入 `HttpOnly` Cookie |
| `POST` | `/api/v1/auth/logout` | 公开 | 注销当前会话并清除 Cookie |
| `GET` | `/api/v1/auth/me` | 已登录 | 获取当前登录用户信息与认证模式（`session` / `api_key`） |
| `POST` | `/api/v1/auth/change-password` | 已登录 | 修改当前用户密码（新密码长度 ≥ 6 位，自动注销其他终端旧会话） |
| `GET` | `/api/v1/auth/users` | `admin` | 查询平台用户列表与角色状态 |
| `POST` | `/api/v1/auth/users` | `admin` | 新建用户（角色支持 `admin` / `engineer` / `viewer`） |
| `PATCH` | `/api/v1/auth/users/<user_id>/role` | `admin`（强制二次密码认证） | 变更员工角色或启停状态（必须携带 `admin_password`） |
| `DELETE` | `/api/v1/auth/users/<user_id>` | `admin`（强制二次密码认证） | 删除员工账号并同步吊销其会话与 API Key |
| `GET` | `/api/v1/auth/api-keys` | `admin`, `engineer` | 查询外部接入凭证（`engineer` 仅可见本人创建项，不回显明文密钥） |
| `POST` | `/api/v1/auth/api-keys` | `admin`, `engineer` | 签发新的 `X-API-Key`（默认 scope 为 `ingest,audit`，仅创建时返回一次明文） |
| `DELETE` | `/api/v1/auth/api-keys/<key_id>` | `admin`, `engineer`（限本人） | 立即吊销指定外部接入凭证 |

### 2. 数据接入、文件上传与 Webhook（`/api/v1/ingest/*`）

| 方法 | 路径 | 权限要求 | 说明 |
| --- | --- | --- | --- |
| `GET` | `/api/v1/ingest/template` | 公开 | 下载标准 96 点功率曲线 CSV 上传模板（UTF-8 BOM） |
| `POST` | `/api/v1/ingest/upload` | `admin`, `engineer` 或 `X-API-Key (ingest)` | 安全上传 `.csv` / `.xlsx` / `.json`（带扩展名白名单与 NaN 门控）并执行批量 SDK 审计入库 |
| `POST` | `/api/v1/ingest/webhook` | `admin`, `engineer` 或 `X-API-Key (ingest)` | 供 TTU / 用采前置机实时推送 JSON 负荷断面并入库审计 |
| `GET` | `/api/v1/ingest/datasets` | 已登录或 `X-API-Key (audit)` | 查询最近 100 条已入库数据集摘要列表 |
| `DELETE` | `/api/v1/ingest/datasets/<ds_id>` | `admin` 或上传者本人 | 删除指定数据集并记录审计日志 |

### 3. 线损审计仿真、3D 图表与运维日志（`/api/v1/audit/*`）

| 方法 | 路径 | 权限要求 | 说明 |
| --- | --- | --- | --- |
| `GET` | `/api/v1/audit/health` | 公开 | 服务健康检查，返回版本号、时间戳及用户/数据集/日志统计 |
| `GET` | `/api/v1/audit/concurrency` | 公开 | 实时查询高并发限流、重计算背压槽位与 SQLite WAL 状态 |
| `GET` | `/api/v1/audit/alerts` | 公开 | 获取实时线损异常红黄警报与网关拦截汇总 |
| `GET` | `/api/v1/audit/overview` | 公开 | 获取中德全量实测基准总览与抽样电表清单 |
| `GET` | `/api/v1/audit/charts-3d` | 公开 | 获取 3D 立体柱状图（`bar3d`）、3D 误差曲面（`surface3d`）及帕累托前沿/五维雷达等全景数据 |
| `POST` | `/api/v1/audit/simulate/meter` | 公开 | 单户 Mode A / B / C 实时编码、求积误差与 DL/T 698.45 字节省流仿真 |
| `POST` | `/api/v1/audit/simulate/symmetry` | 公开 | 四维对称契约故障注入（算子失配 / 相位偏移）与网关拦截对比仿真 |
| `POST` | `/api/v1/audit/simulate/triage` | 公开 | 动态置信带 + 3 日 Telescoping 跨日假异常 / 真实高损二级分流仿真 |
| `GET` | `/api/v1/audit/logs` | `admin`, `engineer`, `viewer` 或 `X-API-Key (audit)` | 查询全链路审计日志（支持 `?limit=60&action=...` 过滤） |

### 4. AI 诊断与外部大模型配置（`/api/v1/ai/*`）

| 方法 | 路径 | 权限要求 | 说明 |
| --- | --- | --- | --- |
| `GET` | `/api/v1/ai/providers` | 公开 | 获取内置主流大模型预设清单与支持协议列表（不含任何密钥） |
| `GET` | `/api/v1/ai/config` | 已登录 | 获取当前外部 AI 接口配置（API Key 一律掩码脱敏回显） |
| `POST` | `/api/v1/ai/config` | `admin`, `engineer` | 保存或更新大模型参数（`provider` / `protocol` / `base_url` / `model` / `api_key` / `local_only_mode`） |
| `DELETE` | `/api/v1/ai/config/key` | `admin`, `engineer` | 清除已持久化的外部 API Key（自动切回内置专家规则引擎） |
| `POST` | `/api/v1/ai/test` | `admin`, `engineer` | 安全连通性探活测试 |
| `POST` | `/api/v1/ai/analyze` | 公开（仅本地规则）/ 已登录工程师 | 基于台区上下文执行 AI 诊断；未登录或只读账号严格锁定为本地内置专家规则引擎 |

> **向后兼容路由**：原 V1 路径 `GET /api/overview`、`POST /api/simulate_meter`、`POST /api/simulate_symmetry_fault`、`POST /api/simulate_triage` 仍保持 100% 兼容。

---

## 五、外部系统接入与外部 AI 大模型配置

### 1. 外部系统 `X-API-Key` Webhook 接入示例

**步骤 A：管理员登录并签发外部接入凭证**

```bash
# 1. 登录获取 Bearer Token
curl -s -X POST http://127.0.0.1:5058/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"GridLoss@2026"}'

# 2. 签发 X-API-Key（仅此次返回明文 api_key，请妥善保存）
curl -s -X POST http://127.0.0.1:5058/api/v1/auth/api-keys \
  -H "Authorization: Bearer <上一步返回的token>" \
  -H "Content-Type: application/json" \
  -d '{"name":"TTU-东区01号终端","scope":"ingest,audit"}'
```

**步骤 B：TTU / 前置机携带 `X-API-Key` 推送 JSON 功率断面**

支持每条记录携带 **96 点**（`00:00..23:45`）、**97 点**（`00:00..24:00`）或 **113 点**（含跨日各 8 点扩展窗口）的 15 min 功率数组（字段名兼容 `power_series`、`p_net_ext` 或扁平列 `P_0..P_95`）：

```python
import urllib.request
import json

API_KEY = "glk_你的外部接入凭证"
payload = {
    "name": "TTU-东区01号终端-日冻结推送",
    "step_min": 60,
    "delta_pct": 2.0,
    "records": [
        {
            "area_id": "T077",
            "meter_id": "T077_U001",
            "date": "2026-12-25",
            "user_type": "光伏产消者",
            "power_series": [1.45] * 40 + [-2.10] * 24 + [1.60] * 32,
        }
    ],
}

req = urllib.request.Request(
    "http://127.0.0.1:5058/api/v1/ingest/webhook",
    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    headers={"Content-Type": "application/json", "X-API-Key": API_KEY},
    method="POST",
)
with urllib.request.urlopen(req, timeout=10) as resp:
    print(json.loads(resp.read().decode("utf-8")))
```

> 若某终端退役或怀疑密钥泄露，可立即调用 `DELETE /api/v1/auth/api-keys/<key_id>` 吊销，吊销后该密钥的所有 Webhook/查询请求将被即刻返回 `401` 拦截。

### 2. 外部 AI 大模型 API Key 配置说明

平台内置标准 OpenAI-Compatible 客户端（[backend/ai_service.py](02_prototype/backend/ai_service.py)），可对接 **DeepSeek**、**OpenAI**、**通义千问（DashScope 兼容模式）**、**硅基流动** 或私有部署的 vLLM/Ollama OpenAI 兼容网关：

1. **持久化配置方式**：以 `admin` 或 `engineer` 角色登录前端右上角「系统设置 → AI 模型」，或调用 `POST /api/v1/ai/config`（注意：系统默认开启 `local_only_mode: true` 纯本地隐私锁，接入公网大模型需显式设为 `false`）：

```bash
curl -s -X POST http://127.0.0.1:5058/api/v1/ai/config \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "provider": "deepseek",
    "base_url": "https://api.deepseek.com/v1",
    "model": "deepseek-chat",
    "api_key": "sk-xxxxxxxxxxxxxxxx",
    "local_only_mode": false
  }'
```

2. **安全与离线容错机制**：
   - API Key 仅保存于本地 SQLite `ai_settings` 表，通过 `GET /api/v1/ai/config` 返回给前端时严格脱敏为 `sk-x****xxxx`，绝不在日志或响应中打印明文；
   - 若不想落盘保存，可在调用 `POST /api/v1/ai/analyze` 时于请求体临时传入 `api_key` / `base_url` / `model`，仅对当次请求生效；
   - 当未配置 API Key、内网隔离无外网或外部接口异常时，系统自动无感切换至内置确定性电力计量专家规则引擎（`GridLoss-Expert-Rules-V1`），保障离线环境 100% 可用。

---

## 六、测试验证与二次维护规范

### 自动化测试与验证命令

```bash
# 1. 运行边端 SDK 单元测试（8 项核心用例）+ 200 户台区 TTU 内存/时延基准
python 02_prototype/tests/test_sdk.py

# 2. 运行 V2 后端全链路集成测试（鉴权、RBAC、CSV/XLSX/JSON 上传、安全拦截、Webhook、AI 脱敏、3D 图表）
python 02_prototype/tests/test_backend_full.py

# 3. 运行高并发压力测试与安全回归测试（40 线程 WAL 并发、429/503 限流背压、全格式接入、契约与参数校验）
python 02_prototype/tests/test_stress_and_security.py

# 4. 重跑中德双底库 V1–V4 全量实测验证（需本地存在 data_cache/ 原始数据文件）
python 01_verification/run_solution_verification.py
```

### 二次开发与团队维护规范

1. **严格分层解耦**：
   - 边端核心算法统一沉淀在 `02_prototype/sdk/boundary_meter_sdk.py`，禁止在路由层或数据库层重复编写求积/降频公式；
   - HTTP 路由蓝图（`backend/routes/*`）仅负责参数校验、鉴权装饰器与响应封装，业务逻辑下沉至 `backend/{auth,ingestion,analytics,ai_service}.py`；
   - 数据结构变更统一在 `backend/db.py` 的 `init_schema()` 中维护，并同步补充 `test_backend_full.py` 集成测试。
2. **新增 API 规范**：
   - 新增业务接口统一归入 `/api/v1/<domain>/*` 蓝图，写操作与敏感读操作必须加注 `@require_auth(roles=..., allow_api_key_scope=...)`，关键状态变更须调用 `db.log_audit(...)` 落盘审计。
3. **离线单文件与在线模板同步**：
   - 修改控制台前端交互后，可通过 `python 02_prototype/build_standalone_ui.py` 同步生成在线模板 `02_prototype/app/templates/index.html` 与离线单文件版 `台区线损审计平台_双击即开.html`。
4. **代码提交与安全红线**：
   - 提交前务必先执行 `test_sdk.py` 与 `test_backend_full.py` 确认全部通过；
   - 严禁将 `.secret_key`、`*.db`、`runtime_data/`、外部大模型真实 API Key 或 `data_cache/` 超大原始缓存提交至仓库。
