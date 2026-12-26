/* ============================================================================
 * 台区线损精益审计平台 V2 · 前端核心交互与应用状态机 (frontend_src/app.js)
 * 支持：
 *   1. 双轨无缝运行：直连 Flask V2 后端 API；双击本地 HTML 自动降级到内置高精度 JS 仿真内核
 *   2. Apple 弹性胶囊导航指示器、同向进出右侧设置抽屉、5 款主题 + 动效偏好持久化
 *   3. 立体 3D 图表控制（3D 柱状图 / 3D 饼图 / 3D 误差地形曲面 / 多系列折线图）与实时联动换肤
 *   4. 账号登录与 RBAC 权限管理、外部系统 X-API-Key 签发吊销、运维审计日志、高并发监控
 *   5. CSV/XLSX/JSON 拖拽安全上传与模板下载、全协议 AI 大模型 API Key 适配与一键专家诊断
 * ============================================================================ */
(function () {
  "use strict";

  const EMBED = JSON.parse(document.getElementById("embedded-data").textContent || "{}");
  const STEP_OF_MIN = { 30: 2, 60: 4, 120: 8, 240: 16 };
  const DAY_LO = 8;
  const DAY_HI = 104;
  const STEP_H = 0.25;

  const AI_PRESETS = {
    builtin_expert: { protocol: "openai_compatible", base_url: "http://127.0.0.1:11434/v1",                      model: "GridLoss-Local-Expert-V2" },
    deepseek:    { protocol: "openai_compatible", base_url: "https://api.deepseek.com/v1",                       model: "deepseek-chat" },
    openai:      { protocol: "openai_compatible", base_url: "https://api.openai.com/v1",                         model: "gpt-4o-mini" },
    gemini:      { protocol: "gemini_native",     base_url: "https://generativelanguage.googleapis.com/v1beta",  model: "gemini-2.5-flash" },
    doubao:      { protocol: "openai_compatible", base_url: "https://ark.cn-beijing.volces.com/api/v3",          model: "doubao-1-5-pro-32k-250115" },
    qwen:        { protocol: "openai_compatible", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
    anthropic:   { protocol: "anthropic_native",  base_url: "https://api.anthropic.com/v1",                      model: "claude-3-5-sonnet-latest" },
    zhipu:       { protocol: "openai_compatible", base_url: "https://open.bigmodel.cn/api/paas/v4",              model: "glm-4-plus" },
    moonshot:    { protocol: "openai_compatible", base_url: "https://api.moonshot.cn/v1",                        model: "moonshot-v1-8k" },
    siliconflow: { protocol: "openai_compatible", base_url: "https://api.siliconflow.cn/v1",                     model: "deepseek-ai/DeepSeek-V3" },
    ollama:      { protocol: "openai_compatible", base_url: "http://127.0.0.1:11434/v1",                         model: "qwen2.5:14b" },
    custom:      { protocol: "openai_compatible", base_url: "",                                                  model: "" }
  };

  const ARCH_DETAILS = {
    end: "当前焦点（端侧）：严格遵循《GB/T 17215.321—2021》与《DL/T 698.45》规约，表码可用时直接走 Level 0 冻结表码；仅在表码缺测或分时段线损溯源时启用曲线积分并下发至 TTU 边侧降频引擎。",
    edge: "当前焦点（边侧 TTU）：每户仅需 113 点 float32 环形缓冲（484 B，200 户 94.5 KB < 1GB 内存的 0.01%），200 户全量 Mode B 编码+重建实测仅 9.93 ms，支持式(10b)精确日界闭环与 Top-K 台区聚合协同回采。",
    cloud: "当前焦点（云侧主站网关 + 高并发防雪崩）：执行算子/步长/相位/通道四维对称硬拦截、令牌桶限流与背压保护；3 日 Telescoping 自动过滤 99.9% 跨日假告警，并支持接入任意外部大模型 API Key 产出专家工单。"
  };

  const state = {
    online: false,
    token: localStorage.getItem("gl_token") || "",
    user: null,
    activeView: "overview",
    meterStep: 60,
    meterDelta: 2.0,
    pieMode: "mode_a",
    autoSpin: false,
    autoSpinTimer: null,
    charts3dData: EMBED.charts3d || null,
    lastMeterSim: null,
    lastSymSim: null,
    lastTriageSim: null,
    datasets: [],
    selectedDatasetId: null,
    aiConfig: {
      provider: localStorage.getItem("gl_ai_provider") || "builtin_expert",
      protocol: localStorage.getItem("gl_ai_protocol") || "openai_compatible",
      base_url: localStorage.getItem("gl_ai_base") || "http://127.0.0.1:11434/v1",
      model: localStorage.getItem("gl_ai_model") || "GridLoss-Local-Expert-V2",
      auth_header: localStorage.getItem("gl_ai_auth_hdr") || "",
      local_only_mode: localStorage.getItem("gl_ai_local_only") !== "0",
      has_api_key: false,
      api_key_masked: ""
    },
    authMode: "login",
    charts: {}
  };

  // ======================== Utilities ========================
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c]));

  function showToast(msg, type = "info") {
    const stack = $("toastStack");
    if (!stack) return;
    const el = document.createElement("div");
    el.className = "toast " + type;
    el.textContent = msg;
    stack.appendChild(el);
    requestAnimationFrame(() => el.classList.add("show"));
    setTimeout(() => {
      el.classList.remove("show");
      setTimeout(() => el.remove(), 260);
    }, 3200);
  }

  function showTooltip(info, x, y) {
    const tip = $("chartTooltip");
    if (!tip) return;
    if (!info) {
      tip.classList.remove("visible");
      return;
    }
    let html = "";
    if (info.title) html += `<div class="tt-title">${esc(info.title)}</div>`;
    if (info.lines && info.lines.length) {
      html += info.lines.map((l) => `<div class="tt-row"><span>${esc(l.label)}</span><strong class="tabular">${esc(l.value)}</strong></div>`).join("");
    } else if (info.text) {
      html += `<div class="tt-row"><span>${esc(info.text)}</span></div>`;
    }
    tip.innerHTML = html;
    tip.classList.add("visible");
    const pad = 14;
    const w = tip.offsetWidth || 180;
    const h = tip.offsetHeight || 60;
    const left = Math.min(window.innerWidth - w - pad, Math.max(pad, x + 14));
    const top = Math.min(window.innerHeight - h - pad, Math.max(pad, y - h - 10));
    tip.style.transform = `translate3d(${Math.round(left)}px, ${Math.round(top)}px, 0)`;
  }

  async function apiFetch(path, opts = {}) {
    const headers = Object.assign({}, opts.headers || {});
    if (state.token && !headers["Authorization"]) {
      headers["Authorization"] = "Bearer " + state.token;
    }
    const resp = await fetch(path, Object.assign({}, opts, { headers }));
    let payload = null;
    try { payload = await resp.json(); } catch (_) { payload = { ok: false, error: `HTTP ${resp.status}` }; }
    if (!resp.ok) {
      const err = new Error((payload && payload.error) || `请求失败 (${resp.status})`);
      err.status = resp.status;
      err.payload = payload;
      throw err;
    }
    return payload;
  }

  // ======================== Offline Equivalent Physics & Math SDK ========================
  const OfflineSDK = {
    trapzWeights(n, dtH) {
      const w = new Array(n).fill(dtH);
      w[0] = 0.5 * dtH;
      w[n - 1] = 0.5 * dtH;
      return w;
    },
    refEnergy15(pExt) {
      let sum = 0;
      for (let i = DAY_LO; i <= DAY_HI; i++) {
        const w = (i === DAY_LO || i === DAY_HI) ? 0.5 * STEP_H : STEP_H;
        sum += pExt[i] * w;
      }
      return sum;
    },
    centerNodes(pExt, s) {
      const m = Math.floor(96 / s);
      const half = Math.floor(s / 2);
      const out = [];
      for (let k = 0; k <= m; k++) {
        const center = DAY_LO + k * s;
        let acc = 0, cnt = 0;
        for (let j = center - half; j <= center + half; j++) {
          const idx = Math.max(0, Math.min(pExt.length - 1, j));
          const wt = (j === center - half || j === center + half) ? 0.5 : 1.0;
          acc += pExt[idx] * wt;
          cnt += wt;
        }
        out.push(acc / Math.max(cnt, 1e-9));
      }
      return out;
    },
    boundaryScalars(pExt, s) {
      if (s <= 1) return [0, 0];
      const half = Math.floor(s / 2);
      const halfIntegral = (startIdx) => {
        let sum = 0;
        for (let i = 0; i <= half; i++) {
          const idx = Math.max(0, Math.min(pExt.length - 1, startIdx + i));
          const w = (i === 0 || i === half) ? 0.5 * STEP_H : STEP_H;
          sum += pExt[idx] * w;
        }
        return sum;
      };
      const d0 = 0.5 * (halfIntegral(DAY_LO - half) - halfIntegral(DAY_LO));
      const dT = 0.5 * (halfIntegral(DAY_HI - half) - halfIntegral(DAY_HI));
      return [d0, dT];
    },
    calcBytes698(pts, triggered, extraB) {
      const p = (EMBED.benchmarks && EMBED.benchmarks.protocol_dlt698_45) || {
        link_layer_overhead_bytes: { total_typical_link_bytes: 28 },
        apdu_header_per_response_frame_bytes: 18,
        max_frame_payload_bytes_typical: 512,
        typical_retransmission_overhead_ratio: 0.03,
        trigger_signaling_roundtrip_bytes: 96
      };
      const oh = p.link_layer_overhead_bytes.total_typical_link_bytes + p.apdu_header_per_response_frame_bytes;
      const fb = (n, eb) => {
        const raw = n * 85 + eb;
        return raw + Math.max(1, Math.ceil(raw / p.max_frame_payload_bytes_typical)) * oh;
      };
      let b = fb(pts, extraB || 0);
      if (triggered) b += p.trigger_signaling_roundtrip_bytes + fb(96, 0);
      return Number((b * (1 + p.typical_retransmission_overhead_ratio)).toFixed(1));
    },
    simulateMeter(meterId, stepMin, deltaPct) {
      const list = (EMBED.demo && EMBED.demo.sample_meters) || [];
      const rec = list.find((m) => m.id === meterId) || list[0];
      const pNet = rec.p_net_ext;
      const pPos = pNet.map((v) => Math.max(v, 0));
      const pNeg = pNet.map((v) => Math.max(-v, 0));
      const eRef = this.refEnergy15(pPos);
      const s = STEP_OF_MIN[stepMin] || 4;
      const dtH = s * STEP_H;
      const nodes = this.centerNodes(pPos, s);
      const w = this.trapzWeights(nodes.length, dtH);
      const eCoarse = nodes.reduce((a, v, i) => a + v * w[i], 0);
      const [d0, dT] = this.boundaryScalars(pPos, s);
      const exactErrPct = Math.abs(d0 - dT) / Math.max(eRef, 1e-12) * 100;
      const coarseErrPct = Math.abs(eCoarse - eRef) / Math.max(eRef, 1e-12) * 100;
      const baseBytes = this.calcBytes698(96, false, 0);
      const ptsCoarse = Math.floor(96 / s);
      const triggeredA = exactErrPct > deltaPct;
      const eA = triggeredA ? eRef : eCoarse;
      const errA = triggeredA ? 0 : coarseErrPct;
      const bA = this.calcBytes698(ptsCoarse, triggeredA, 0);
      const bB = this.calcBytes698(ptsCoarse, false, 6);
      const modeCStep = Math.max(stepMin, 60);
      const sc = STEP_OF_MIN[modeCStep] || 4;
      const ptsC = Math.floor(96 / sc) + 2 * Math.floor(sc / 2);
      const bC = this.calcBytes698(ptsC, false, 0);
      const bCoarse = this.calcBytes698(ptsCoarse, false, 0);

      return {
        meter: Object.assign({}, rec, { p_net_ext: undefined }),
        step_min: stepMin,
        half_window_h: Number((dtH / 2).toFixed(2)),
        eref_pos_kwh: Number(eRef.toFixed(4)),
        boundary_scalar_0_kwh: Number(d0.toFixed(5)),
        boundary_scalar_T_kwh: Number(dT.toFixed(5)),
        boundary_net_error_kwh: Number((d0 - dT).toFixed(5)),
        coarse_uncomp_err_pct: Number(coarseErrPct.toFixed(4)),
        base_bytes_85: baseBytes,
        modes: {
          coarse_only: { name: `无补偿 ${stepMin}min 中心窗梯形`, energy_kwh: Number(eCoarse.toFixed(4)), err_pct: Number(coarseErrPct.toFixed(4)), points: ptsCoarse, bytes_85: bCoarse, saving_pct: Number(((1 - bCoarse / baseBytes) * 100).toFixed(2)), triggered: false },
          mode_a: { name: `Mode A（式10b精确闭环, δ=${deltaPct}%）`, energy_kwh: Number(eA.toFixed(4)), err_pct: Number(errA.toFixed(4)), points: triggeredA ? ptsCoarse + 96 : ptsCoarse, bytes_85: bA, saving_pct: Number(((1 - bA / baseBytes) * 100).toFixed(2)), triggered: triggeredA },
          mode_b: { name: "Mode B（零点+6B单标量零误差配平）", energy_kwh: Number(eRef.toFixed(4)), err_pct: 0, points: ptsCoarse, bytes_85: bB, saving_pct: Number(((1 - bB / baseBytes) * 100).toFixed(2)), triggered: false },
          mode_c: { name: `Mode C（${modeCStep}/15min 零滞后变步长）`, energy_kwh: Number(eRef.toFixed(4)), err_pct: 0, points: ptsC, bytes_85: bC, saving_pct: Number(((1 - bC / baseBytes) * 100).toFixed(2)), triggered: false }
        },
        series: {
          t_ext: pNet.map((_, i) => Number(((i - DAY_LO) * 0.25).toFixed(2))),
          p_pos_ext: pPos.map((v) => Number(v.toFixed(3))),
          p_neg_ext: pNeg.map((v) => Number(v.toFixed(3))),
          t_coarse: nodes.map((_, i) => Number((i * dtH).toFixed(2))),
          nodes_coarse: nodes.map((v) => Number(v.toFixed(3)))
        }
      };
    },
    simulateSymmetry(areaCode, lam0Pct, stepMin, consumerOp, phaseShiftMin) {
      const areas = (EMBED.demo && EMBED.demo.demo_areas) || [];
      const area = areas.find((a) => a.area === areaCode) || areas[0];
      const day0 = area.days_5[0];
      const pc = day0.p_pos_ext;
      const ec = this.refEnergy15(pc);
      const lam0 = lam0Pct / 100;
      const eloss = lam0 * ec / (1 - lam0);
      const p0 = 0.30 * eloss / 24;
      let sqInt = 0;
      for (let i = DAY_LO; i <= DAY_HI; i++) {
        const w = (i === DAY_LO || i === DAY_HI) ? 0.5 * STEP_H : STEP_H;
        sqInt += pc[i] * pc[i] * w;
      }
      const kk = 0.70 * eloss / Math.max(sqInt, 1e-12);
      const ps = pc.map((v) => v + p0 + kk * v * v);
      const s = STEP_OF_MIN[stepMin] || 4;
      const dtH = s * STEP_H;
      const nmS = this.centerNodes(ps, s);
      const w = this.trapzWeights(nmS.length, dtH);
      const esHat = nmS.reduce((a, v, i) => a + v * w[i], 0);
      const shiftSteps = Math.round(phaseShiftMin / 15);
      let pcShift = pc;
      if (shiftSteps !== 0) {
        const len = pc.length;
        const k = ((shiftSteps % len) + len) % len;
        pcShift = pc.slice(k).concat(pc.slice(0, k));
      }
      const nmC = this.centerNodes(pcShift, s);
      let ecHat;
      if (consumerOp === "rect_left") {
        ecHat = nmC.slice(0, -1).reduce((a, v) => a + v * dtH, 0);
      } else if (consumerOp === "mode_b") {
        const [d0c, dTc] = this.boundaryScalars(pcShift, s);
        ecHat = nmC.reduce((a, v, i) => a + v * w[i], 0) - d0c + dTc;
      } else {
        ecHat = nmC.reduce((a, v, i) => a + v * w[i], 0);
      }
      const lamRaw = (esHat - ecHat) / Math.max(esHat, 1e-12) * 100;
      const violations = [];
      if (consumerOp === "rect_left") violations.push("维度1失配：供侧采用复合梯形，售侧采用左侧矩形（算子不一致）");
      if (phaseShiftMin !== 0) violations.push(`维度3失配：供售两侧中心窗时钟相位偏移 ${phaseShiftMin} min`);
      const passed = violations.length === 0;
      const [d0s, dTs] = this.boundaryScalars(ps, s);
      const [d0c0, dTc0] = this.boundaryScalars(pc, s);
      const nmC0 = this.centerNodes(pc, s);
      const ecBase = nmC0.reduce((a, v, i) => a + v * w[i], 0);
      const esClean = (consumerOp === "mode_b" && phaseShiftMin === 0) ? (esHat - d0s + dTs) : esHat;
      const ecClean = (consumerOp === "mode_b" && phaseShiftMin === 0) ? (ecBase - d0c0 + dTc0) : ecBase;
      const lamClean = (esClean - ecClean) / Math.max(esClean, 1e-12) * 100;
      return {
        area: areaCode,
        date: day0.date,
        lambda_true_pct: lam0Pct,
        raw_unprotected: { lambda_hat_pct: Number(lamRaw.toFixed(4)), abs_err_pp: Number(Math.abs(lamRaw - lam0Pct).toFixed(4)), rel_err_pct: Number((Math.abs(lamRaw - lam0Pct) / Math.max(lam0Pct, 1e-9) * 100).toFixed(2)) },
        gateway_audit: { passed, action: passed ? "PASS_SYMMETRIC" : "REJECT_AND_REALIGN_SYMMETRIC", violations },
        after_gateway_protected: { lambda_hat_pct: Number(lamClean.toFixed(4)), abs_err_pp: Number(Math.abs(lamClean - lam0Pct).toFixed(5)), rel_err_pct: Number((Math.abs(lamClean - lam0Pct) / Math.max(lam0Pct, 1e-9) * 100).toFixed(3)) }
      };
    },
    simulateTriage(areaCode, scenario, magPct, lam0Pct) {
      const areas = (EMBED.demo && EMBED.demo.demo_areas) || [];
      const area = areas.find((a) => a.area === areaCode) || areas[0];
      const lam0 = lam0Pct / 100;
      const es3 = [], ec3 = [], dates3 = [];
      let epsC0 = 0;
      area.days_5.slice(0, 3).forEach((d, idx) => {
        const ec = this.refEnergy15(d.p_pos_ext);
        const es = ec + lam0 * ec / (1 - lam0);
        if (idx === 0) {
          const nm = this.centerNodes(d.p_pos_ext, 4);
          const w = this.trapzWeights(nm.length, 1.0);
          epsC0 = Math.abs(nm.reduce((a, v, i) => a + v * w[i], 0) - ec) / Math.max(ec, 1e-12) * 100;
        }
        es3.push(es); ec3.push(ec); dates3.push(d.date);
      });
      const r = magPct / 100;
      if (scenario === "cross_day_shift") { const sh = r * ec3[0]; ec3[0] -= sh; ec3[1] += sh; }
      else if (scenario === "neg_loss_shift") { const sh = Math.max(r, 0.06) * ec3[0]; ec3[0] += sh; ec3[1] -= sh; }
      else if (scenario === "true_theft") { for (let i = 0; i < 3; i++) ec3[i] *= (1 - r); }
      const dailyLams = [0, 1, 2].map((i) => Number(((es3[i] - ec3[i]) / es3[i] * 100).toFixed(4)));
      const lam3d = (es3.reduce((a, b) => a + b, 0) - ec3.reduce((a, b) => a + b, 0)) / es3.reduce((a, b) => a + b, 0) * 100;
      const dev1d = Math.abs(dailyLams[0] - lam0Pct);
      const dev3d = Math.abs(lam3d - lam0Pct);
      // 与后端 DynamicConfidenceBandTriage 数学口径完全一致
      const scaleN = Math.sqrt(Math.max(1.0, 35.0 / Math.max(area.median_nhh, 1)));
      const quadBand = Math.max(0.012 * scaleN, 0.035 * Math.abs(epsC0));
      const dynamicBandPp = Number(Math.hypot(quadBand, 0.15).toFixed(4));
      const band1d = Number(Math.max(dynamicBandPp, 0.50).toFixed(4));
      const band3d = 0.35;
      let status = "NORMAL_OR_WITHIN_BAND";
      let verdict = "NORMAL";
      let dispatch = false;
      let reason = `当日偏离 ${dev1d.toFixed(3)} pp 位于动态误差置信带 ±${band1d.toFixed(3)} pp 内，判定为正常或可解释统计扰动，免派单。`;
      if (dev1d > band1d && dev3d <= band3d) {
        status = "CROSS_DAY_SHIFT_FALSE_ALARM";
        verdict = "FALSE_ALARM_CROSS_DAY_SHIFT";
        dispatch = false;
        reason = `当日线损偏离 ${dev1d.toFixed(3)} pp 越限，但 3 日 Telescoping 累计偏离仅 ${dev3d.toFixed(3)} pp (≤ ${band3d.toFixed(2)} pp)，证实为跨日边界能量转移假异常，已自动脱敏拦截。`;
      } else if (dev1d > band1d) {
        status = "CONFIRMED_TRUE_ANOMALY";
        verdict = "TRUE_ANOMALY_DISPATCH";
        dispatch = true;
        const direction = dailyLams[0] < 0 ? "负损/串户/光伏反送口径异常" : (lam3d > lam0Pct ? "持续高损/窃电嫌疑" : "持续低损/漏计嫌疑");
        reason = `当日偏离 ${dev1d.toFixed(3)} pp 且 3 日累计偏离 ${dev3d.toFixed(3)} pp 双重越限，判定为【${direction}】，建议派单联动等效电阻与户变拓扑核查。`;
      }
      return {
        area: areaCode, area_desc: area.desc, median_nhh: area.median_nhh,
        dates_3d: dates3, daily_lams_pct: dailyLams,
        status, dispatch_workorder: dispatch,
        lam_baseline_pct: lam0Pct,
        lam_day_pct: dailyLams[0], lam_1d_pct: dailyLams[0],
        lam_3d_telescoping_pct: Number(lam3d.toFixed(4)), lam_3d_pct: Number(lam3d.toFixed(4)),
        dev_1d_pp: Number(dev1d.toFixed(4)), dev_3d_pp: Number(dev3d.toFixed(4)),
        dynamic_band_pp: dynamicBandPp, band_1d_pp: band1d, band_3d_pp: band3d,
        verdict, action: reason, reason,
        single_day_legacy_alarm: dev1d > 0.50
      };
    },
    localExpertAI(ctx, question) {
      const m = ctx.meter_sim;
      const s = ctx.symmetry_sim;
      const t = ctx.triage_sim;
      const lines = [
        "【内置电力线损专家规则引擎 · 诊断报告】",
        `诊断焦点：${question || "综合降频与线损治理评估"}`,
        ""
      ];
      if (m) {
        lines.push(`1. 单户边界机制（${m.meter.tag || m.meter.label || m.meter.id}，步长 ${m.step_min} min）：`);
        lines.push(`   - 参考受电量 ${m.eref_pos_kwh} kWh，日界净残差 ${(m.boundary_net_error_kwh).toFixed(4)} kWh，无补偿粗档误差 ${m.coarse_uncomp_err_pct}%。`);
        lines.push(`   - Mode A 误差 ${m.modes.mode_a.err_pct}%（${m.modes.mode_a.triggered ? "精准触发15min重算" : "粗档直接放行"}，字节净省 ${m.modes.mode_a.saving_pct}%）；Mode B 仅追加 6 字节即达 0.00% 浮点零误差且净省 ${m.modes.mode_b.saving_pct}%。`);
      }
      if (s) {
        lines.push(`2. 四维对称契约审计（${s.area}，真实线损 ${s.lambda_true_pct}%）：`);
        lines.push(`   - 无防护计算线损 ${s.raw_unprotected.lambda_hat_pct}%（绝对偏差 ${s.raw_unprotected.abs_err_pp} pp）；网关状态：${s.gateway_audit.passed ? "对称合规" : "已自动拦截并强制重构"}，修正后偏差降至 ${s.after_gateway_protected.abs_err_pp} pp。`);
      }
      if (t) {
        const b1 = t.band_1d_pp ?? t.dynamic_band_pp ?? 0.5;
        const b3 = t.band_3d_pp ?? 0.35;
        lines.push(`3. 二级分流与运维派单（${t.area}，户数 ${t.median_nhh}）：`);
        lines.push(`   - 单日偏差 ${t.dev_1d_pp} pp（动态带 ±${b1} pp），3 日聚合偏差 ${t.dev_3d_pp} pp（3 日带 ±${b3} pp）。`);
        lines.push(`   - 研判结论：${t.action || t.reason || ""}`);
      }
      lines.push("", "4. 工程落地建议：优先启用 Level 0 表码直读；曲积分核算推荐 TTU 部署 Mode A-60（免改主站规约）或 Mode B-120（需 6B 扩展字段）；如需调用外部大模型生成深度定制报告，请在右上角设置 → AI 模型中填入任意厂商 API Key。");
      return lines.join("\n");
    }
  };

  // ======================== Theme & Motion Persistence ========================
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("gl_theme", theme);
    document.querySelectorAll("[data-theme-pick]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.themePick === theme);
    });
    // Sync all mounted 2D/3D canvas charts immediately
    Object.values(state.charts).forEach((ctrl) => {
      if (ctrl && typeof ctrl.setTheme === "function") ctrl.setTheme();
    });
  }

  function applyMotion(motion) {
    document.documentElement.setAttribute("data-motion", motion);
    localStorage.setItem("gl_motion", motion);
    document.querySelectorAll("[data-motion-pick]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.motionPick === motion);
    });
  }

  // ======================== Sliding Capsule Navigation ========================
  function moveNavIndicator(activeBtn) {
    const track = $("navTrack");
    const ind = $("navIndicator");
    if (!track || !ind || !activeBtn) return;
    const x = activeBtn.offsetLeft - 3;
    ind.style.width = activeBtn.offsetWidth + "px";
    ind.style.transform = `translate3d(${Math.max(0, x)}px, 0, 0)`;
  }

  function switchView(viewId) {
    state.activeView = viewId;
    document.querySelectorAll(".view-panel").forEach((p) => {
      p.classList.toggle("active", p.id === "view-" + viewId);
    });
    let activeBtn = null;
    document.querySelectorAll(".nav-btn").forEach((b) => {
      const on = b.dataset.view === viewId;
      b.classList.toggle("active", on);
      if (on) activeBtn = b;
    });
    moveNavIndicator(activeBtn);

    requestAnimationFrame(() => {
      if (viewId === "overview") ensureOverviewCharts();
      if (viewId === "charts3d") ensure3DCharts();
      if (viewId === "meter") runMeterSimulation();
      if (viewId === "symmetry") runSymmetrySimulation();
      if (viewId === "triage") runTriageSimulation();
      if (viewId === "ingest") refreshDatasets();
    });
  }

  // ======================== Charts Mounting ========================
  function ensureOverviewCharts() {
    if (!window.GridCharts || !state.charts3dData) return;
    const lm = state.charts3dData.line_multi;
    if (!state.charts.ovLine && $("ovLineCanvas")) {
      state.charts.ovLine = window.GridCharts.mountMultiLine($("ovLineCanvas"), lm, { onHover: showTooltip });
    } else if (state.charts.ovLine) {
      state.charts.ovLine.resize && state.charts.ovLine.resize();
      state.charts.ovLine.setTheme();
    }
    if (!state.charts.ovCov && $("ovCovCanvas")) {
      state.charts.ovCov = window.GridCharts.mountAreaCoverage($("ovCovCanvas"), lm.area_coverage, { onHover: showTooltip });
    } else if (state.charts.ovCov) {
      state.charts.ovCov.resize && state.charts.ovCov.resize();
      state.charts.ovCov.setTheme();
    }
  }

  function ensure3DCharts() {
    if (!window.GridCharts || !state.charts3dData) return;
    const d = state.charts3dData;
    if (!state.charts.bar3d && $("bar3dCanvas")) {
      state.charts.bar3d = window.GridCharts.mountBar3D($("bar3dCanvas"), d.bar3d, { onHover: showTooltip });
    } else if (state.charts.bar3d) {
      state.charts.bar3d.resize && state.charts.bar3d.resize();
      state.charts.bar3d.setTheme();
    }

    if (!state.charts.surface3d && $("surface3dCanvas")) {
      state.charts.surface3d = window.GridCharts.mountSurface3D($("surface3dCanvas"), d.surface3d, { onHover: showTooltip });
    } else if (state.charts.surface3d) {
      state.charts.surface3d.resize && state.charts.surface3d.resize();
      state.charts.surface3d.setTheme();
    }

    if (!state.charts.pareto && $("paretoCanvas") && d.pareto_frontier) {
      state.charts.pareto = window.GridCharts.mountParetoFrontier($("paretoCanvas"), d.pareto_frontier);
    } else if (state.charts.pareto) {
      state.charts.pareto.resize && state.charts.pareto.resize();
      state.charts.pareto.setTheme();
    }

    if (!state.charts.radar && $("radarCanvas") && d.radar_modes) {
      state.charts.radar = window.GridCharts.mountRadarModes($("radarCanvas"), d.radar_modes);
    } else if (state.charts.radar) {
      state.charts.radar.resize && state.charts.radar.resize();
      state.charts.radar.setTheme();
    }

    if (!state.charts.gov && $("govCanvas") && d.governance_impact) {
      state.charts.gov = window.GridCharts.mountGovernanceImpact($("govCanvas"), d.governance_impact);
    } else if (state.charts.gov) {
      state.charts.gov.resize && state.charts.gov.resize();
      state.charts.gov.setTheme();
    }

    if (!state.charts.topk && $("topkCanvas") && d.topk_collab) {
      state.charts.topk = window.GridCharts.mountTopKCollab($("topkCanvas"), d.topk_collab);
    } else if (state.charts.topk) {
      state.charts.topk.resize && state.charts.topk.resize();
      state.charts.topk.setTheme();
    }

    if (!state.charts.line3d && $("line3dCanvas")) {
      state.charts.line3d = window.GridCharts.mountMultiLine($("line3dCanvas"), d.line_multi, { onHover: showTooltip });
    } else if (state.charts.line3d) {
      state.charts.line3d.resize && state.charts.line3d.resize();
      state.charts.line3d.setTheme();
    }
  }

  function remountAllCharts() {
    Object.keys(state.charts).forEach((k) => {
      if (state.charts[k] && state.charts[k].destroy) state.charts[k].destroy();
      delete state.charts[k];
    });
    if (state.activeView === "overview") ensureOverviewCharts();
    if (state.activeView === "charts3d") ensure3DCharts();
    if (state.activeView === "meter" && state.lastMeterSim && $("oscCanvas")) {
      state.charts.osc = window.GridCharts.mountOscilloscope($("oscCanvas"), state.lastMeterSim, { onHover: showTooltip });
    }
  }

  // ======================== Simulations ========================
  async function runMeterSimulation() {
    const meterId = $("selMeter").value;
    const stepMin = state.meterStep;
    const deltaPct = state.meterDelta;
    let res;
    if (state.online) {
      try {
        res = await apiFetch("/api/v1/audit/simulate/meter", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ meter_id: meterId, step_min: stepMin, delta_pct: deltaPct })
        });
      } catch (_) {
        res = OfflineSDK.simulateMeter(meterId, stepMin, deltaPct);
      }
    } else {
      res = OfflineSDK.simulateMeter(meterId, stepMin, deltaPct);
    }
    state.lastMeterSim = res;

    $("meterMetaBanner").innerHTML = [
      `<span>参考受电 <strong class="tabular">${res.eref_pos_kwh} kWh</strong></span>`,
      `<span>左边界 d₀ <strong class="tabular">${res.boundary_scalar_0_kwh} kWh</strong></span>`,
      `<span>右边界 d_T <strong class="tabular">${res.boundary_scalar_T_kwh} kWh</strong></span>`,
      `<span>净残差 <strong class="tabular">${res.boundary_net_error_kwh} kWh</strong></span>`,
      `<span>无补偿误差 <strong class="tabular">${res.coarse_uncomp_err_pct}%</strong></span>`,
      `<span>基线字节 <strong class="tabular">${res.base_bytes_85} B</strong></span>`
    ].join("");

    if (window.GridCharts && $("oscCanvas")) {
      if (!state.charts.osc) {
        state.charts.osc = window.GridCharts.mountOscilloscope($("oscCanvas"), res, { onHover: showTooltip });
      } else {
        state.charts.osc.resize && state.charts.osc.resize();
        state.charts.osc.update(res);
      }
    }

    const cards = [
      { key: "mode_a", tag: res.modes.mode_a.triggered ? "触发 15min 补发" : "粗档直接放行", cls: res.modes.mode_a.triggered ? "warn" : "ok" },
      { key: "mode_b", tag: "零误差 6B 配平", cls: "ok" },
      { key: "mode_c", tag: "零滞后变步长", cls: "info" }
    ];
    $("modeCompareGrid").innerHTML = cards.map((c) => {
      const m = res.modes[c.key];
      return `
        <article class="card">
          <div class="card-head">
            <div class="card-title">${esc(m.name)}</div>
            <span class="badge ${c.cls}">${esc(c.tag)}</span>
          </div>
          <div class="kpi-val tabular" style="margin: 4px 0 8px;">净省 ${m.saving_pct}%</div>
          <div class="meta-kv">
            <div><span>核算电量</span><strong class="tabular">${m.energy_kwh} kWh</strong></div>
            <div><span>相对误差</span><strong class="tabular">${m.err_pct}%</strong></div>
            <div><span>通信点数</span><strong class="tabular">${m.points} 点</strong></div>
            <div><span>DL/T 698 字节</span><strong class="tabular">${m.bytes_85} B</strong></div>
          </div>
        </article>
      `;
    }).join("");
  }

  async function runSymmetrySimulation() {
    const area = $("symArea").value;
    const op = $("symOp").value;
    const phase = Number($("symPhase").value);
    const step = Number($("symStep").value);
    const lam = Number($("symLam").value);
    let res;
    if (state.online) {
      try {
        res = await apiFetch("/api/v1/audit/simulate/symmetry", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ area, lambda_pct: lam, step_min: step, consumer_operator: op, phase_shift_min: phase })
        });
      } catch (_) {
        res = OfflineSDK.simulateSymmetry(area, lam, step, op, phase);
      }
    } else {
      res = OfflineSDK.simulateSymmetry(area, lam, step, op, phase);
    }
    state.lastSymSim = res;

    const dims = [
      { title: "维度 1 · 积分算子契约", pass: op !== "rect_left", desc: op === "rect_left" ? "失配：供侧梯形 vs 售侧左矩形" : "一致：供售双侧同步算子" },
      { title: "维度 2 · 步长与窗口契约", pass: true, desc: `一致：双侧同为 ${step} min 中心窗` },
      { title: "维度 3 · 时钟相位同步", pass: phase === 0, desc: phase === 0 ? "一致：0 min 严格对齐" : `失配：售侧滞后 ${phase} min` },
      { title: "维度 4 · 正反向双通道", pass: true, desc: "一致：受电/上网双通道分离" }
    ];
    $("symDimGrid").innerHTML = dims.map((d) => `
      <div class="dim-card ${d.pass ? "pass" : "fail"}">
        <div class="dim-title">${esc(d.title)}</div>
        <div class="dim-desc">${esc(d.desc)}</div>
      </div>
    `).join("");

    const badge = $("symGateBadge");
    badge.className = "badge " + (res.gateway_audit.passed ? "ok" : "err");
    badge.textContent = res.gateway_audit.passed ? "四维校验通过" : "已拦截不对称故障";

    $("symCompareCards").innerHTML = `
      <div class="sub-card">
        <div class="kpi-label">无防护原始计算线损率</div>
        <div class="kpi-val tabular">${res.raw_unprotected.lambda_hat_pct}%</div>
        <div class="kpi-delta ${res.raw_unprotected.abs_err_pp > 0.2 ? "neg" : "pos"}">绝对误差 ${res.raw_unprotected.abs_err_pp} pp（相对 ${res.raw_unprotected.rel_err_pct}%）</div>
      </div>
      <div class="sub-card">
        <div class="kpi-label">对称网关自动对齐后线损率</div>
        <div class="kpi-val tabular">${res.after_gateway_protected.lambda_hat_pct}%</div>
        <div class="kpi-delta pos">绝对误差降至 ${res.after_gateway_protected.abs_err_pp} pp（目标真值 ${res.lambda_true_pct}%）</div>
      </div>
    `;

    const vd = $("symVerdict");
    if (res.gateway_audit.passed) {
      vd.className = "verdict-banner safe";
      vd.textContent = `网关放行（${res.gateway_audit.action}）：供售两侧满足四维对称契约，线损估计无系统偏置。`;
    } else {
      vd.className = "verdict-banner danger";
      vd.textContent = `网关拦截并自动重构（${res.gateway_audit.action}）：${res.gateway_audit.violations.join("；")}。已自动将误差从 ${res.raw_unprotected.abs_err_pp} pp 压降至 ${res.after_gateway_protected.abs_err_pp} pp。`;
    }
  }

  async function runTriageSimulation() {
    const area = $("triArea").value;
    const scenario = $("triScenario").value;
    const mag = Number($("triMag").value);
    let res;
    if (state.online) {
      try {
        res = await apiFetch("/api/v1/audit/simulate/triage", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ area, scenario, magnitude_pct: mag, lambda_pct: 5.0 })
        });
      } catch (_) {
        res = OfflineSDK.simulateTriage(area, scenario, mag, 5.0);
      }
    } else {
      res = OfflineSDK.simulateTriage(area, scenario, mag, 5.0);
    }
    state.lastTriageSim = res;

    const badge = $("triStatusBadge");
    const verdict = res.verdict || (
      res.status === "CROSS_DAY_SHIFT_FALSE_ALARM" ? "FALSE_ALARM_CROSS_DAY_SHIFT"
      : (res.status === "CONFIRMED_TRUE_ANOMALY" ? "TRUE_ANOMALY_DISPATCH" : "NORMAL")
    );
    const actionText = res.action || res.reason || "完成分流研判";
    const band1d = res.band_1d_pp ?? Math.max(Number(res.dynamic_band_pp ?? 0.5), 0.5);
    const band3d = res.band_3d_pp ?? 0.35;
    const lam3d = res.lam_3d_pct ?? res.lam_3d_telescoping_pct ?? 0;

    let vCls = "safe", vLabel = "正常运行";
    if (verdict === "FALSE_ALARM_CROSS_DAY_SHIFT") { vCls = "warn"; vLabel = "拦截跨日假告警"; }
    else if (verdict === "TRUE_ANOMALY_DISPATCH") { vCls = "danger"; vLabel = "派发真异常工单"; }
    badge.className = "badge " + (vCls === "safe" ? "ok" : (vCls === "warn" ? "warn" : "err"));
    badge.textContent = vLabel;

    $("triResultBox").innerHTML = `
      <div class="verdict-banner ${vCls}">${esc(actionText)}</div>
      <div class="grid-2" style="margin-top: 12px;">
        <div class="sub-card">
          <div class="kpi-label">单日偏离 vs 动态 1 日带</div>
          <div class="kpi-val tabular">${res.dev_1d_pp} pp <span class="card-sub">/ ±${band1d} pp</span></div>
          <div class="kpi-delta ${res.single_day_legacy_alarm ? "neg" : "pos"}">传统静态 ±0.50 pp：${res.single_day_legacy_alarm ? "已触发误告警" : "未触发"}</div>
        </div>
        <div class="sub-card">
          <div class="kpi-label">3 日聚合偏离 vs 3 日带</div>
          <div class="kpi-val tabular">${res.dev_3d_pp} pp <span class="card-sub">/ ±${band3d} pp</span></div>
          <div class="kpi-delta ${res.dev_3d_pp > band3d ? "neg" : "pos"}">3 日聚合线损率：${lam3d}%（基准 5.00%）</div>
        </div>
      </div>
      <div class="table-wrap" style="margin-top: 12px;">
        <table class="data-table">
          <thead><tr><th>核算日期</th><th>当日表观线损率</th><th>与 5.00% 基准偏差</th><th>台区信息</th></tr></thead>
          <tbody>
            ${res.dates_3d.map((dt, i) => `
              <tr>
                <td class="tabular">${esc(dt)}</td>
                <td class="tabular"><strong>${res.daily_lams_pct[i]}%</strong></td>
                <td class="tabular">${(res.daily_lams_pct[i] - 5.0).toFixed(4)} pp</td>
                <td>${esc(res.area)}（${res.median_nhh} 户）</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;
  }

  // ======================== File Upload & Datasets ========================
  function padSeriesTo113(vals) {
    if (vals.length === 113) return vals.slice();
    let arr = vals.slice();
    if (arr.length === 96) arr.push(arr[arr.length - 1]);
    if (arr.length === 97) {
      return new Array(8).fill(arr[0]).concat(arr, new Array(8).fill(arr[arr.length - 1]));
    }
    throw new Error(`单条功率序列点数必须为 96、97 或 113（15 min 步长），当前收到 ${vals.length} 点`);
  }

  function evaluateSeriesListLocally(seriesList, filename) {
    if (!seriesList.length) throw new Error("上传数据为空，未解析到任何有效表计记录");
    const stepMin = Number($("upStep").value) || 60;
    const deltaPct = Number($("upDelta").value) || 2.0;
    const s = STEP_OF_MIN[stepMin] || 4;
    const coarsePts = Math.floor(96 / s);
    let totalE = 0, trigCnt = 0;
    const coarseErrs = [];
    for (let r = 0; r < seriesList.length; r++) {
      const vals = seriesList[r];
      if (!Array.isArray(vals) || vals.some((v) => !Number.isFinite(v))) {
        throw new Error(`第 ${r + 1} 条记录存在缺失值 NaN 或非数值，门控已拒绝插补`);
      }
      const ext = padSeriesTo113(vals);
      const pPos = ext.map((v) => Math.max(v, 0));
      const eRef = OfflineSDK.refEnergy15(pPos);
      const [d0, dT] = OfflineSDK.boundaryScalars(pPos, s);
      const errPct = eRef >= 1e-6 ? Math.abs(d0 - dT) / eRef * 100 : 0;
      coarseErrs.push(errPct);
      if (errPct > deltaPct) trigCnt++;
      totalE += eRef;
    }
    coarseErrs.sort((a, b) => a - b);
    const p95Idx = Math.min(coarseErrs.length - 1, Math.floor(0.95 * (coarseErrs.length - 1)));
    const count = seriesList.length;
    const trigRate = (trigCnt / count) * 100;
    const savingA = (1 - (coarsePts + (trigCnt / count) * 96) / 96) * 100;
    const totalRefR = Number(totalE.toFixed(3));
    const saveAR = Number(savingA.toFixed(2));
    return {
      id: Date.now(),
      name: filename || "本地离线解析批次",
      source_type: "browser_local",
      record_count: count,
      created_at: new Date().toLocaleString(),
      summary: {
        record_count: count,
        records: count,
        step_min: stepMin,
        delta_pct: deltaPct,
        total_ref_pos_kwh: totalRefR,
        total_ref_kwh: totalRefR,
        coarse_p95_err_pct: Number(coarseErrs[p95Idx].toFixed(4)),
        mode_a_trigger_rate_pct: Number(trigRate.toFixed(2)),
        mode_a_point_saving_pct: saveAR,
        mode_a_net_saving_pct: saveAR,
        mode_b_max_err_pct: 0.0
      }
    };
  }

  function splitDelimitedLine(line, delim) {
    if (delim !== ",") return line.split(delim);
    const out = [];
    let cur = "";
    let inQuotes = false;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (ch === '"') {
        if (inQuotes && line[i + 1] === '"') {
          cur += '"';
          i++;
        } else {
          inQuotes = !inQuotes;
        }
      } else if (ch === delim && !inQuotes) {
        out.push(cur);
        cur = "";
      } else {
        cur += ch;
      }
    }
    out.push(cur);
    return out;
  }

  function parsePowerColSortKey(colName) {
    const parts = colName.trim().split("_").slice(1).map((x) => Number(x));
    return parts.every((n) => Number.isFinite(n)) ? parts : [Infinity];
  }

  function comparePowerColKeys(aParts, bParts) {
    const len = Math.max(aParts.length, bParts.length);
    for (let i = 0; i < len; i++) {
      const av = aParts[i] ?? 0;
      const bv = bParts[i] ?? 0;
      if (av !== bv) return av - bv;
    }
    return 0;
  }

  function parseCsvLocally(text, filename) {
    const cleaned = text.replace(/^\uFEFF/, "").trim();
    const lines = cleaned.split(/\r?\n/).filter((ln) => ln.trim().length > 0);
    if (lines.length < 2) throw new Error("CSV 文件至少需要表头和一行数据");
    const firstLine = lines[0];
    const delim = firstLine.includes("\t") ? "\t" : (firstLine.includes(";") ? ";" : (firstLine.includes("|") ? "|" : ","));
    const headers = splitDelimitedLine(firstLine, delim).map((s) => s.trim().toLowerCase());
    const pColRe = /^p_\d+(?:_\d+)*$/i;
    const pCols = [];
    headers.forEach((h, idx) => {
      if (pColRe.test(h)) {
        pCols.push({ idx, key: parsePowerColSortKey(h), raw: h });
      }
    });
    pCols.sort((a, b) => comparePowerColKeys(a.key, b.key));
    const pIdx = pCols.map((c) => c.idx);
    if (![96, 97, 113].includes(pIdx.length)) {
      throw new Error(`未找到完整的 96/97/113 点功率列（P_0..P_95 或 P_00_00..P_23_45），当前仅识别到 ${pIdx.length} 列`);
    }
    const seriesList = [];
    for (let r = 1; r < lines.length; r++) {
      const cols = splitDelimitedLine(lines[r], delim);
      const vals = pIdx.map((i) => {
        const raw = cols[i] == null ? "" : cols[i].trim();
        if (raw === "") return NaN;
        return Number(raw);
      });
      seriesList.push(vals);
    }
    return evaluateSeriesListLocally(seriesList, filename);
  }

  function parseJsonRecordsLocally(arr, filename) {
    if (!Array.isArray(arr) || !arr.length) throw new Error("JSON 文件未包含有效记录数组");
    const pColRe = /^p_\d+(?:_\d+)*$/i;
    const seriesList = arr.map((row, idx) => {
      if (!row || typeof row !== "object") throw new Error(`第 ${idx + 1} 条 JSON 记录必须是对象`);
      if (Array.isArray(row.p_net_ext)) return row.p_net_ext.map((x) => (x === "" || x == null ? NaN : Number(x)));
      if (Array.isArray(row.power_series)) return row.power_series.map((x) => (x === "" || x == null ? NaN : Number(x)));
      const pKeys = Object.keys(row).filter((k) => pColRe.test(k.trim()));
      pKeys.sort((a, b) => comparePowerColKeys(parsePowerColSortKey(a), parsePowerColSortKey(b)));
      if (!pKeys.length) throw new Error(`第 ${idx + 1} 条 JSON 记录缺少 power_series / p_net_ext 或 P_0..P_95 字段`);
      return pKeys.map((k) => (row[k] === "" || row[k] == null ? NaN : Number(row[k])));
    });
    return evaluateSeriesListLocally(seriesList, filename);
  }

  async function handleFileUpload(file) {
    if (!file) return;
    if (file.size > 20 * 1024 * 1024) {
      showToast("文件体积超过 20 MB 安全上限，请分批上传", "err");
      return;
    }
    const ext = "." + (file.name.split(".").pop() || "").toLowerCase();
    const allowed = [".csv", ".tsv", ".txt", ".xlsx", ".xls", ".json", ".jsonl", ".ndjson", ".xml", ".zip"];
    if (!allowed.includes(ext)) {
      showToast("暂不支持该可执行/未知文件类型，支持 CSV/TSV/TXT/XLSX/XLS/JSON/JSONL/XML/ZIP", "err");
      return;
    }
    const box = $("uploadResultBox");
    box.innerHTML = `<div class="verdict-banner safe">正在校验并解析 ${esc(file.name)} ...</div>`;

    if (state.online) {
      if (!state.user) {
        showToast("在线入库需要登录账号（默认 admin / GridLoss@2026）", "err");
        openLoginModal();
        box.innerHTML = "";
        return;
      }
      try {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("name", file.name);
        fd.append("step_min", $("upStep").value);
        fd.append("delta_pct", $("upDelta").value);
        const res = await apiFetch("/api/v1/ingest/upload", { method: "POST", body: fd });
        const ds = res.dataset;
        const sm = ds.summary || {};
        const totalKwh = sm.total_ref_pos_kwh ?? sm.total_ref_kwh ?? "-";
        const saveA = sm.mode_a_point_saving_pct ?? sm.mode_a_net_saving_pct ?? "-";
        box.innerHTML = `<div class="verdict-banner safe">入库成功（ID #${ds.id}）：共 ${ds.record_count} 条户-日，总参考电量 ${totalKwh} kWh，Mode A 净省 ${saveA}%，Mode B 最大误差 ${sm.mode_b_max_err_pct ?? 0}%。</div>`;
        showToast("数据集已通过 SDK 校验并安全入库", "ok");
        await refreshDatasets();
        return;
      } catch (e) {
        box.innerHTML = `<div class="verdict-banner danger">上传失败：${esc(e.message)}</div>`;
        showToast(e.message, "err");
        return;
      }
    }

    // Offline local CSV/TSV/TXT/JSON/JSONL preview parsing
    try {
      if ([".xlsx", ".xls", ".zip", ".xml"].includes(ext)) {
        throw new Error(`离线双击模式暂仅直解 CSV/TSV/TXT/JSON/JSONL；请在本地或服务器部署 Python 后端导入 ${ext} 并在本机闭环解析入库`);
      }
      const text = await file.text();
      let ds;
      if ([".csv", ".tsv", ".txt"].includes(ext)) {
        ds = parseCsvLocally(text, file.name);
      } else {
        const arr = ext === ".jsonl" || ext === ".ndjson"
          ? text.trim().split(/\r?\n/).filter(Boolean).map((ln) => JSON.parse(ln))
          : (() => { const j = JSON.parse(text); return Array.isArray(j) ? j : (j.records || j.data || j.items || [j]); })();
        ds = parseJsonRecordsLocally(arr, file.name);
      }
      state.datasets.unshift(ds);
      renderDatasetList();
      const sm = ds.summary || {};
      box.innerHTML = `<div class="verdict-banner safe">离线解析完成（${esc(ds.name)}）：共 ${ds.record_count} 条，总参考电量 ${sm.total_ref_pos_kwh} kWh，Mode A 净省 ${sm.mode_a_point_saving_pct}%，Mode B 误差 ${sm.mode_b_max_err_pct}%。启动后端后可持久化入库。</div>`;
      showToast("本地解析完成", "ok");
    } catch (e) {
      box.innerHTML = `<div class="verdict-banner danger">${esc(e.message)}</div>`;
      showToast(e.message, "err");
    }
  }

  async function refreshDatasets() {
    if (state.online && state.user) {
      try {
        const res = await apiFetch("/api/v1/ingest/datasets");
        state.datasets = res.datasets || [];
      } catch (_) {}
    }
    renderDatasetList();
  }

  function renderDatasetList() {
    const list = $("datasetList");
    $("datasetCountLbl").textContent = `${state.datasets.length} 批次`;
    if (!state.datasets.length) {
      list.innerHTML = `<div class="card-sub" style="padding: 12px 0;">暂无上传批次。可点击右上角“下载标准 96 点 CSV 模板”后直接拖入测试。</div>`;
      return;
    }
    list.innerHTML = state.datasets.map((ds) => {
      const sm = ds.summary || {};
      const trig = Number(sm.mode_a_trigger_rate_pct ?? 0);
      const totalKwh = sm.total_ref_pos_kwh ?? sm.total_ref_kwh ?? "-";
      const saveA = sm.mode_a_point_saving_pct ?? sm.mode_a_net_saving_pct ?? "-";
      const riskCls = trig > 25 ? "err" : (trig > 10 ? "warn" : "ok");
      return `
        <div class="dataset-item">
          <div>
            <div class="ds-name">${esc(ds.name)} <span class="badge info">${esc(ds.source_type || "file")}</span> <span class="badge ${riskCls}">触发 ${trig}%</span></div>
            <div class="card-sub tabular">${ds.record_count} 条 · 参考电量 ${totalKwh} kWh · Mode A 净省 ${saveA}% · Mode B 误差 ${sm.mode_b_max_err_pct ?? 0}%</div>
          </div>
          <div style="display:flex;gap:6px;flex-shrink:0;">
            <button class="btn btn-primary btn-sm" data-analyze-ds="${ds.id}" type="button">分析此数据</button>
            <button class="btn btn-ghost btn-sm" data-del-ds="${ds.id}" type="button">删除</button>
          </div>
        </div>
      `;
    }).join("");
    list.querySelectorAll("[data-analyze-ds]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = Number(btn.dataset.analyzeDs);
        const ds = state.datasets.find((x) => x.id === id);
        if (!ds) return;
        state.selectedDatasetId = ds.id;
        const sm = ds.summary || {};
        const totalKwh = sm.total_ref_pos_kwh ?? sm.total_ref_kwh ?? "-";
        const saveA = sm.mode_a_point_saving_pct ?? sm.mode_a_net_saving_pct ?? "-";
        $("uploadResultBox").innerHTML = `
          <div class="verdict-banner ${(sm.mode_a_trigger_rate_pct || 0) > 25 ? "danger" : "safe"}">
            <strong>【数据集深度审计 · ${esc(ds.name)}】</strong><br>
            样本量：${ds.record_count} 户-日 · 步长 ${sm.step_min || 60} min · 门限 δ=${sm.delta_pct || 2.0}%<br>
            参考总受电量：${totalKwh} kWh · Mode A 触发补发率：${sm.mode_a_trigger_rate_pct ?? 0}% · Mode A 净省率：${saveA}% · Mode B 最大误差：${sm.mode_b_max_err_pct ?? 0}%
          </div>
        `;
        if ($("aiContextScope")) $("aiContextScope").value = "latest_dataset";
        if ($("aiQuestion")) $("aiQuestion").value = `请针对刚选中的实测上传数据集「${ds.name}」（共 ${ds.record_count} 条，参考电量 ${totalKwh} kWh，Mode A 净省 ${saveA}%）给出异常标红排查与降频策略配置建议。`;
        runAIAnalysis();
        showToast(`已选中「${ds.name}」并启动本地深度分析`, "ok");
      });
    });
    list.querySelectorAll("[data-del-ds]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.delDs);
        if (state.online) {
          try {
            await apiFetch(`/api/v1/ingest/datasets/${id}`, { method: "DELETE" });
            showToast("已删除数据集 #" + id, "ok");
            refreshDatasets();
          } catch (e) { showToast(e.message, "err"); }
        } else {
          state.datasets = state.datasets.filter((x) => x.id !== id);
          renderDatasetList();
        }
      });
    });
  }

  function downloadTemplate() {
    if (state.online) {
      window.open("/api/v1/ingest/template", "_blank");
      return;
    }
    const cols = ["area_id", "meter_id", "date", "user_type"].concat(Array.from({ length: 96 }, (_, i) => "P_" + i));
    const p1 = Array.from({ length: 96 }, (_, i) => {
      const t = i * 0.25;
      const v = Math.max(0.1, 0.6 + 1.4 * Math.exp(-0.5 * Math.pow((t - 8.0) / 1.5, 2)) + 2.2 * Math.exp(-0.5 * Math.pow((t - 19.5) / 2.0, 2)));
      return v.toFixed(3);
    });
    const p2 = Array.from({ length: 96 }, (_, i) => {
      const t = i * 0.25;
      const v = 0.8 + 1.5 * Math.exp(-0.5 * Math.pow((t - 20.0) / 1.8, 2)) - 4.2 * Math.exp(-0.5 * Math.pow((t - 12.5) / 2.2, 2));
      return v.toFixed(3);
    });
    const row1 = ["T099", "T099_U001", "2026-12-25", "普通居民用户"].concat(p1);
    const row2 = ["T099", "T099_U002", "2026-12-25", "光伏产消者"].concat(p2);
    const csv = "\uFEFF" + cols.join(",") + "\n" + row1.join(",") + "\n" + row2.join(",") + "\n";
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "gridloss_upload_template_96pts.csv";
    a.click();
    showToast("已生成并下载 96 点标准模板", "ok");
  }

  // ======================== AI Analysis & Multi-Protocol Config ========================
  async function loadAIConfig() {
    if (state.online && state.user) {
      try {
        const res = await apiFetch("/api/v1/ai/config");
        if (res.config) state.aiConfig = Object.assign(state.aiConfig, res.config);
      } catch (_) {}
    }
    syncAIConfigUI();
  }

  function syncAIConfigUI() {
    const c = state.aiConfig;
    const hasKey = Boolean(c.has_api_key || c.has_key);
    const masked = c.api_key_masked || c.key_masked || "";
    const localOnly = c.local_only_mode !== false;
    if ($("aiLocalOnly")) $("aiLocalOnly").checked = localOnly;
    if ($("aiLocalOnlyLabel")) {
      $("aiLocalOnlyLabel").textContent = localOnly ? "已开启 · 仅限本地" : "已解锁 · 允许外部API";
      $("aiLocalOnlyLabel").style.color = localOnly ? "var(--green)" : "var(--amber)";
    }
    if ($("aiPreset")) $("aiPreset").value = AI_PRESETS[c.provider] ? c.provider : "custom";
    if ($("aiProtocol") && c.protocol) $("aiProtocol").value = c.protocol;
    if ($("aiBaseUrl")) $("aiBaseUrl").value = c.base_url || "";
    if ($("aiModel")) $("aiModel").value = c.model || "";
    if ($("aiAuthHeader")) $("aiAuthHeader").value = c.auth_header || "";
    const status = $("aiKeyMaskStatus");
    const badge = $("aiEngineBadge");
    if (localOnly && c.provider !== "ollama" && !(c.base_url || "").includes("127.0.0.1") && !(c.base_url || "").includes("localhost")) {
      if (status) status.textContent = hasKey ? `已存(${masked}) · 受本地隐私锁保护` : "纯本地模式";
      if (badge) { badge.className = "badge ok"; badge.textContent = "纯本地算力引擎"; }
    } else if (hasKey || c.provider === "ollama") {
      if (status) status.textContent = hasKey ? `已配置 (${masked || "sk-***"})` : "本地免 Key";
      if (badge) { badge.className = "badge ok"; badge.textContent = `${c.provider || "本地AI"} · ${c.model}`; }
    } else {
      if (status) status.textContent = "未配置（使用本地专家引擎）";
      if (badge) { badge.className = "badge info"; badge.textContent = "内置本地专家引擎"; }
    }
  }

  async function saveAIConfig() {
    const provider = $("aiPreset").value;
    const protocol = $("aiProtocol").value;
    const base_url = $("aiBaseUrl").value.trim();
    const model = $("aiModel").value.trim();
    const auth_header = $("aiAuthHeader").value.trim();
    const api_key = $("aiApiKey").value.trim();
    const local_only_mode = $("aiLocalOnly") ? $("aiLocalOnly").checked : true;

    localStorage.setItem("gl_ai_provider", provider);
    localStorage.setItem("gl_ai_protocol", protocol);
    localStorage.setItem("gl_ai_base", base_url);
    localStorage.setItem("gl_ai_model", model);
    localStorage.setItem("gl_ai_auth_hdr", auth_header);
    localStorage.setItem("gl_ai_local_only", local_only_mode ? "1" : "0");

    if (state.online && state.user) {
      try {
        const body = { provider, protocol, base_url, model, auth_header, local_only_mode };
        if (api_key) body.api_key = api_key;
        const res = await apiFetch("/api/v1/ai/config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body)
        });
        state.aiConfig = res.config;
        $("aiApiKey").value = "";
        syncAIConfigUI();
        showToast(local_only_mode ? "AI 配置已保存（纯本地隐私锁生效中）" : "AI 协议与密钥已安全保存", "ok");
        return;
      } catch (e) {
        showToast(e.message, "err");
        return;
      }
    }
    state.aiConfig = Object.assign(state.aiConfig, {
      provider, protocol, base_url, model, auth_header, local_only_mode,
      has_api_key: Boolean(api_key) || state.aiConfig.has_api_key,
      api_key_masked: api_key ? api_key.slice(0, 4) + "****" + api_key.slice(-4) : state.aiConfig.api_key_masked
    });
    $("aiApiKey").value = "";
    syncAIConfigUI();
    showToast("配置已保存在本机浏览器（启动本地 Python 后端后可持久化入库）", "info");
  }

  async function clearAIConfig() {
    if (state.online && state.user) {
      try {
        const res = await apiFetch("/api/v1/ai/config/key", { method: "DELETE" });
        state.aiConfig = res.config;
      } catch (e) { showToast(e.message, "err"); return; }
    } else {
      state.aiConfig.has_api_key = false;
      state.aiConfig.api_key_masked = "";
      state.aiConfig.has_key = false;
      state.aiConfig.key_masked = "";
    }
    if ($("aiApiKey")) $("aiApiKey").value = "";
    syncAIConfigUI();
    showToast("已清除外部 AI API Key，自动回退内置专家规则引擎", "ok");
  }

  async function testAIConnection() {
    if (!state.online) {
      showToast("连通性探测需启动 Python 后端服务（避免浏览器跨域限制）", "info");
      return;
    }
    const payload = {
      provider: $("aiPreset").value,
      protocol: $("aiProtocol").value,
      base_url: $("aiBaseUrl").value.trim(),
      model: $("aiModel").value.trim(),
      auth_header: $("aiAuthHeader").value.trim(),
      local_only_mode: $("aiLocalOnly") ? $("aiLocalOnly").checked : true
    };
    const typedKey = $("aiApiKey").value.trim();
    if (typedKey) payload.api_key = typedKey;
    try {
      const res = await apiFetch("/api/v1/ai/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      showToast(res.message || "AI 通道测试通过", res.connected ? "ok" : "info");
    } catch (e) {
      showToast("连通测试失败：" + e.message, "err");
    }
  }

  async function runAIAnalysis() {
    const out = $("aiOutputBox");
    const q = $("aiQuestion").value.trim();
    const scope = $("aiContextScope").value;
    const targetDs = state.datasets.find((x) => x.id === state.selectedDatasetId) || state.datasets[0] || null;
    const ctx = {
      scope,
      meter_sim: state.lastMeterSim,
      symmetry_sim: state.lastSymSim,
      triage_sim: state.lastTriageSim,
      latest_dataset: targetDs
    };
    out.innerHTML = `<div class="ai-placeholder">正在调用分析引擎，请稍候...</div>`;

    if (state.online) {
      try {
        const res = await apiFetch("/api/v1/ai/analyze", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ context: ctx, question: q })
        });
        const modeMap = {
          external_llm: `外部大模型 · ${res.provider || "LLM"}`,
          builtin_expert: "内置本地专家规则引擎",
          builtin_expert_local_only: "纯本地隐私锁 · 本地专家引擎",
          fallback_after_error: "异常安全回退 · 本地专家引擎"
        };
        const engineLabel = modeMap[res.mode] || res.engine || res.provider || "本地专家引擎";
        const badgeCls = res.mode === "fallback_after_error" ? "warn" : "ok";
        const warnHtml = res.warning ? `<div class="verdict-banner warn" style="margin-bottom:8px;">${esc(res.warning)}</div>` : "";
        out.innerHTML = `${warnHtml}<div class="ai-meta-line"><span class="badge ${badgeCls}">${esc(engineLabel)}</span><span class="card-sub">${esc(res.model || "")}</span></div><pre class="ai-pre">${esc(res.report || res.answer || "")}</pre>`;
        return;
      } catch (e) {
        showToast("后端分析失败，已回退本地专家规则：" + e.message, "err");
      }
    }
    const report = OfflineSDK.localExpertAI(ctx, q);
    out.innerHTML = `<div class="ai-meta-line"><span class="badge info">内置专家规则引擎</span><span class="card-sub">离线零延迟</span></div><pre class="ai-pre">${esc(report)}</pre>`;
  }

  // ======================== Auth, RBAC, API Keys & Logs ========================
  async function checkBackendAndSession() {
    const chip = $("runtimeChip");
    const txt = $("runtimeChipText");
    if (window.location.protocol === "file:") {
      state.online = false;
    } else {
      try {
        const h = await fetch("/api/v1/audit/health");
        if (!h.ok) throw new Error("offline");
        const hj = await h.json();
        state.online = Boolean(hj && hj.ok);
      } catch (_) {
        state.online = false;
      }
    }

    if (state.online) {
      chip.className = "status-chip online";
      txt.textContent = "Python V2 后端在线";
      try {
        const c3 = await apiFetch("/api/v1/audit/charts-3d");
        if (c3 && c3.bar3d) state.charts3dData = c3;
      } catch (_) {}
      if (state.token) {
        try {
          const me = await apiFetch("/api/v1/auth/me");
          state.user = me.user;
        } catch (_) {
          state.user = null;
          state.token = "";
          localStorage.removeItem("gl_token");
        }
      } else {
        state.user = null;
      }
      await refreshDatasets();
      if (state.user) await loadAIConfig();
    } else {
      chip.className = "status-chip offline";
      txt.textContent = "离线仿真内核";
      state.user = null;
    }
    renderAuthUI();
  }

  function renderAuthUI() {
    const pill = $("userPillName");
    const box = $("authStateBox");
    const adminBox = $("adminUserMgmtBox");
    if (state.user) {
      pill.textContent = `${state.user.display_name || state.user.username} (${state.user.role})`;
      box.innerHTML = `
        <div class="sub-card">
          <div class="card-title">${esc(state.user.display_name || state.user.username)}</div>
          <div class="card-sub">账号：${esc(state.user.username)} · 角色：<strong>${esc(state.user.role)}</strong></div>
          <div class="action-row" style="margin-top: 10px;">
            <button class="btn btn-danger btn-sm" id="btnDoLogout" type="button">安全退出登录</button>
          </div>
        </div>
      `;
      $("btnDoLogout").addEventListener("click", doLogout);
      if (adminBox) {
        adminBox.style.display = state.user.role === "admin" ? "block" : "none";
        if (state.user.role === "admin") refreshOrgUsers();
      }
      refreshApiKeysAndLogs();
    } else {
      pill.textContent = state.online ? "登录维护" : "演示模式";
      box.innerHTML = `
        <div class="sub-card">
          <div class="card-title">${state.online ? "当前为访客预览模式" : "离线双击演示模式"}</div>
          <div class="card-sub">${state.online ? "登录后可上传入库数据、配置外部 AI API Key、管理接入凭证与维护账号。" : "当前直接运行在本地浏览器内。运行“启动Python后端审计平台.bat”即可开启完整账号登录、SQLite 入库与外部接入。"}</div>
          ${state.online ? `<button class="btn btn-primary btn-sm" id="btnPromptLogin" type="button" style="margin-top:10px;">立即登录（默认 admin）</button>` : ""}
        </div>
      `;
      if ($("btnPromptLogin")) $("btnPromptLogin").addEventListener("click", openLoginModal);
      if (adminBox) adminBox.style.display = "none";
    }
  }

  async function doLogin(e) {
    e.preventDefault();
    const u = $("loginUser").value.trim();
    const p = $("loginPass").value;
    const dn = $("regDisplayName") ? $("regDisplayName").value.trim() : "";
    $("loginErrorBox").textContent = "";
    if (!state.online) {
      $("loginErrorBox").textContent = "当前为离线 HTML 模式，请先启动本地 Python 后端服务再登录/注册。";
      return;
    }
    const isReg = state.authMode === "register";
    try {
      const endpoint = isReg ? "/api/v1/auth/register" : "/api/v1/auth/login";
      const payload = isReg ? { username: u, password: p, display_name: dn || u } : { username: u, password: p };
      const res = await apiFetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      state.token = res.token;
      state.user = res.user;
      localStorage.setItem("gl_token", res.token);
      closeLoginModal();
      renderAuthUI();
      await refreshDatasets();
      await loadAIConfig();
      showToast(isReg ? `注册成功！已为您自动登录：${res.user.display_name}` : `欢迎回来，${res.user.display_name || res.user.username}`, "ok");
    } catch (err) {
      $("loginErrorBox").textContent = err.message;
    }
  }

  async function doLogout() {
    try { await apiFetch("/api/v1/auth/logout", { method: "POST" }); } catch (_) {}
    state.token = "";
    state.user = null;
    localStorage.removeItem("gl_token");
    renderAuthUI();
    showToast("已退出登录", "info");
  }

  async function refreshOrgUsers() {
    if (!state.online || !state.user || state.user.role !== "admin") return;
    const box = $("orgUserList");
    if (!box) return;
    try {
      const res = await apiFetch("/api/v1/auth/users");
      const users = res.users || [];
      box.innerHTML = users.map((u) => {
        const isSelf = u.id === state.user.id;
        return `
          <div class="dataset-item" style="flex-direction:column;align-items:stretch;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <div class="ds-name">${esc(u.display_name || u.username)} <span class="card-sub">(${esc(u.username)})</span></div>
              <span class="badge ${u.role === "admin" ? "err" : (u.role === "engineer" ? "ok" : "info")}">${esc(u.role)}</span>
            </div>
            <div class="user-row-actions">
              <select class="select" data-role-sel="${u.id}" style="padding:4px 8px;font-size:12px;flex:1;" ${isSelf ? "disabled" : ""}>
                <option value="admin" ${u.role === "admin" ? "selected" : ""}>管理员 (admin)</option>
                <option value="engineer" ${u.role === "engineer" ? "selected" : ""}>员工工程师 (engineer)</option>
                <option value="viewer" ${u.role === "viewer" ? "selected" : ""}>只读员工 (viewer)</option>
              </select>
              ${isSelf ? `<span class="card-sub">当前登录</span>` : `
                <button class="btn btn-primary btn-sm" data-save-role="${u.id}" type="button">授权变更</button>
                <button class="btn btn-danger btn-sm" data-del-user="${u.id}" type="button">删除员工</button>
              `}
            </div>
          </div>
        `;
      }).join("");

      box.querySelectorAll("[data-save-role]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const uid = Number(btn.dataset.saveRole);
          const role = box.querySelector(`[data-role-sel="${uid}"]`).value;
          const pwd = ($("adminReauthPass") && $("adminReauthPass").value) || "";
          if (!pwd) { showToast("请输入管理员二次身份认证密码后再授权变更", "err"); $("adminReauthPass").focus(); return; }
          try {
            await apiFetch(`/api/v1/auth/users/${uid}/role`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ role, admin_password: pwd, require_reauth: true })
            });
            showToast("管理员二次认证通过，员工权限已更新", "ok");
            refreshOrgUsers();
          } catch (e) { showToast(e.message, "err"); }
        });
      });

      box.querySelectorAll("[data-del-user]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const uid = Number(btn.dataset.delUser);
          const pwd = ($("adminReauthPass") && $("adminReauthPass").value) || "";
          if (!pwd) { showToast("删除员工前必须输入管理员二次认证密码", "err"); $("adminReauthPass").focus(); return; }
          try {
            await apiFetch(`/api/v1/auth/users/${uid}`, {
              method: "DELETE",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ admin_password: pwd })
            });
            showToast("已通过二次认证并删除该员工账号及在线会话", "ok");
            refreshOrgUsers();
          } catch (e) { showToast(e.message, "err"); }
        });
      });
    } catch (_) {}
  }

  async function refreshAlerts() {
    let alerts = [
      { id: "A1", severity: "critical", area: "T003", title: "真异常红警：持续窃电 / 互感器欠计风险", detail: "连续 3 日聚合线损持续偏离动态置信带（+1.43 pp > ±0.36 pp），需立即派发外勤稽查工单。", metric: "3日偏差 +1.43 pp", jump: "triage", status: "待派单" },
      { id: "A2", severity: "critical", area: "T003", title: "四维对称契约硬拦截：供售算子失配", detail: "检测到售电侧误配左侧矩形积分，若放行将引发 1.1394 pp 虚假线损雪崩，网关已自动拦截重构。", metric: "偏差 1.14 → 0.009 pp", jump: "symmetry", status: "已标红拦截" },
      { id: "A3", severity: "critical", area: "T007", title: "高危低户数台区标红（2 户极端波动）", detail: "传统静态阈值覆盖率跌至 77.0% 极易误报，已强制切换户数自适配冷启动动态置信带（达 100%）。", metric: "覆盖 77% → 100%", jump: "triage", status: "动态保护中" },
      { id: "A4", severity: "warning", area: "产消台区", title: "光伏产消者日界半窗超阈精准触发", detail: "69,257 留出户-日中 7.97% 日界陡变户已精准补发 15min 曲线；白天云遮误触发已归零。", metric: "净省 67.03%", jump: "meter", status: "精准闭环" },
      { id: "A5", severity: "warning", area: "T007", title: "跨日冻结移位假异常已自动隔离", detail: "单日线损波动触发传统 ±0.50 pp 告警，但 3 日 Telescoping 自动收敛抵消，已免除无效派单。", metric: "误报率 99.9% → 0.1%", jump: "triage", status: "已拦截假警" },
      { id: "A6", severity: "warning", area: "本地网关", title: "全本地算力隐私锁与 429/503 限流护航", detail: "强制禁止敏感数据外传云端；突发并发超限时自动触发令牌桶 429 与 503 背压保护，保障零丢包。", metric: "40线程 0锁冲突", jump: "ingest", status: "纯本地闭环" }
    ];
    if (state.online) {
      try {
        const res = await apiFetch("/api/v1/audit/alerts");
        if (res && Array.isArray(res.alerts) && res.alerts.length) alerts = res.alerts;
      } catch (_) {}
    }
    const crit = alerts.filter((a) => a.severity === "critical").length;
    const warn = alerts.filter((a) => a.severity !== "critical").length;
    if ($("alertBellCount")) $("alertBellCount").textContent = String(crit);
    if ($("alertCritPill")) $("alertCritPill").textContent = `${crit} 项红警标红`;
    if ($("alertWarnPill")) $("alertWarnPill").textContent = `${warn} 项黄警拦截`;
    const grid = $("overviewAlertList");
    if (!grid) return;
    grid.innerHTML = alerts.map((a) => `
      <div class="alert-item ${a.severity === "critical" ? "critical" : "warning"}">
        <div class="alert-item-top">
          <span class="badge ${a.severity === "critical" ? "err" : "warn"}">${esc(a.area || "全局")} · ${a.severity === "critical" ? "红警标红" : "黄警分流"}</span>
          <span class="card-sub tabular">${esc(a.metric || "")}</span>
        </div>
        <div class="alert-item-title">${esc(a.title)}</div>
        <div class="alert-item-desc">${esc(a.detail)}</div>
        <div class="alert-item-foot">
          <strong style="color:${a.severity === "critical" ? "var(--red)" : "var(--amber)"};">${esc(a.status || "监测中")}</strong>
          <button class="btn btn-ghost btn-sm" data-alert-jump="${esc(a.jump || "triage")}" type="button">立即处置 →</button>
        </div>
      </div>
    `).join("");
    grid.querySelectorAll("[data-alert-jump]").forEach((b) => {
      b.addEventListener("click", () => switchView(b.dataset.alertJump));
    });
  }

  async function refreshApiKeysAndLogs() {
    if (!state.online) return;
    try {
      const cr = await apiFetch("/api/v1/audit/concurrency");
      const m = cr.concurrency || cr.metrics || cr;
      if ($("concStatusBadge")) {
        $("concStatusBadge").className = "badge ok";
        $("concStatusBadge").textContent = m.rate_limit_enabled === false ? "限流已暂停" : "保护运行中";
      }
      if ($("concDetailText")) {
        $("concDetailText").textContent = `在途重算 ${m.inflight_heavy ?? 0}/${m.max_heavy_inflight ?? 16} · 总请求 ${m.total_requests ?? 0} · 429限流 ${m.rate_limited_429 ?? 0} · 503背压 ${m.shed_503 ?? 0} · 活跃桶 ${m.active_buckets ?? 0}`;
      }
    } catch (_) {}
    if (!state.user) return;
    try {
      const kr = await apiFetch("/api/v1/auth/api-keys");
      const kl = $("apiKeyList");
      const items = kr.api_keys || [];
      kl.innerHTML = items.length ? items.map((k) => `
        <div class="dataset-item">
          <div>
            <div class="ds-name">${esc(k.name)} <span class="badge ${k.is_active ? "ok" : "err"}">${k.is_active ? "有效" : "已吊销"}</span></div>
            <div class="card-sub tabular">${esc(k.key_prefix)}... · ${esc(k.scope)}</div>
          </div>
          ${k.is_active ? `<button class="btn btn-danger btn-sm" data-revoke-key="${k.id}" type="button">吊销</button>` : ""}
        </div>
      `).join("") : `<div class="card-sub">暂未签发外部接入凭证。</div>`;
      kl.querySelectorAll("[data-revoke-key]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await apiFetch(`/api/v1/auth/api-keys/${btn.dataset.revokeKey}`, { method: "DELETE" });
          showToast("已吊销外部 API Key", "ok");
          refreshApiKeysAndLogs();
        });
      });
    } catch (_) {}

    try {
      const lr = await apiFetch("/api/v1/audit/logs?limit=25");
      const ll = $("auditLogList");
      const logs = lr.logs || [];
      ll.innerHTML = logs.length ? logs.map((l) => `
        <div class="log-item">
          <span class="badge ${l.status === "OK" ? "ok" : "err"}">${esc(l.action)}</span>
          <span class="log-actor">${esc(l.actor)}</span>
          <span class="card-sub tabular">${esc((l.created_at || "").replace("T", " ").replace("Z", ""))}</span>
        </div>
      `).join("") : `<div class="card-sub">暂无日志</div>`;
    } catch (_) {}
  }

  // ======================== Drawer & Modal Controls ========================
  function openDrawer(tab) {
    $("drawerScrim").classList.add("open");
    $("settingsDrawer").classList.add("open");
    $("settingsDrawer").setAttribute("aria-hidden", "false");
    if (tab) switchDrawerTab(tab);
  }
  function closeDrawer() {
    $("drawerScrim").classList.remove("open");
    $("settingsDrawer").classList.remove("open");
    $("settingsDrawer").setAttribute("aria-hidden", "true");
  }
  function switchDrawerTab(tab) {
    document.querySelectorAll(".drawer-tab").forEach((b) => b.classList.toggle("active", b.dataset.dtab === tab));
    document.querySelectorAll(".drawer-pane").forEach((p) => p.classList.toggle("active", p.id === "dpane-" + tab));
    if (tab === "api") refreshApiKeysAndLogs();
  }
  function openLoginModal() {
    $("loginModal").classList.add("open");
    $("loginModal").setAttribute("aria-hidden", "false");
  }
  function closeLoginModal() {
    $("loginModal").classList.remove("open");
    $("loginModal").setAttribute("aria-hidden", "true");
  }

  // ======================== Bootstrap ========================
  function populateSelects() {
    const meters = (EMBED.demo && EMBED.demo.sample_meters) || [];
    $("selMeter").innerHTML = meters.map((m) => `<option value="${esc(m.id)}">${esc(m.tag || m.label || m.id)}（${esc(m.area || "")} · ${esc(m.date || "")}）</option>`).join("");
    const areas = (EMBED.demo && EMBED.demo.demo_areas) || [];
    const areaOpts = areas.map((a) => `<option value="${esc(a.area)}">${esc(a.area)} · ${esc(a.desc)}（${a.median_nhh}户）</option>`).join("");
    $("symArea").innerHTML = areaOpts;
    $("triArea").innerHTML = areaOpts;
    if (areas.some((a) => a.area === "T007")) $("triArea").value = "T007";
  }

  function bindEvents() {
    // Nav tabs & jump buttons
    document.querySelectorAll(".nav-btn").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));
    document.querySelectorAll("[data-jump]").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.jump)));
    window.addEventListener("resize", () => moveNavIndicator(document.querySelector(".nav-btn.active")));

    // Architecture interactive cards
    document.querySelectorAll(".arch-stage").forEach((st) => {
      st.addEventListener("click", () => {
        document.querySelectorAll(".arch-stage").forEach((x) => x.classList.remove("active"));
        st.classList.add("active");
        $("archDetailBar").textContent = ARCH_DETAILS[st.dataset.stage] || "";
      });
    });

    // 3D studio controls
    $("btnReset3DAll").addEventListener("click", () => {
      ["bar3d", "surface3d", "pareto", "radar"].forEach((k) => {
        if (state.charts[k] && state.charts[k].resetView) {
          const pct = state.charts[k].resetView();
          const lbl = $("zoomVal-" + k);
          if (lbl && typeof pct === "number") lbl.textContent = pct + "%";
        }
      });
      showToast("已复位全部 3D 与效能图表视角及缩放比例", "info");
    });
    document.querySelectorAll("[data-zoom-target]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.zoomTarget;
        const dir = Number(btn.dataset.zoomDir || 0);
        const ctrl = state.charts[key];
        if (!ctrl) return;
        const pct = dir === 0
          ? (ctrl.resetView ? ctrl.resetView() : 100)
          : (ctrl.zoom ? ctrl.zoom(dir) : 100);
        const lbl = $("zoomVal-" + key);
        if (lbl && typeof pct === "number") lbl.textContent = pct + "%";
      });
    });
    $("btnAutoSpin").addEventListener("click", () => {
      state.autoSpin = !state.autoSpin;
      $("btnAutoSpin").textContent = state.autoSpin ? "暂停自动旋转" : "开启柔和自转";
      ["bar3d", "surface3d"].forEach((k) => {
        if (state.charts[k] && state.charts[k].setAutoSpin) state.charts[k].setAutoSpin(state.autoSpin);
      });
    });

    // Meter oscilloscope controls
    $("selMeter").addEventListener("change", runMeterSimulation);
    $("stepSegGroup").querySelectorAll(".seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        $("stepSegGroup").querySelectorAll(".seg-btn").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        state.meterStep = Number(b.dataset.step);
        runMeterSimulation();
      });
    });
    $("rngDelta").addEventListener("input", (e) => {
      state.meterDelta = Number(e.target.value);
      $("valDelta").textContent = state.meterDelta.toFixed(1) + "%";
      runMeterSimulation();
    });
    $("btnAskAIMeter").addEventListener("click", () => {
      switchView("ingest");
      $("aiContextScope").value = "current_sim";
      runAIAnalysis();
    });

    // Symmetry & Triage
    $("symLam").addEventListener("input", (e) => { $("symLamVal").textContent = Number(e.target.value).toFixed(1) + "%"; });
    $("symLam").addEventListener("change", runSymmetrySimulation);
    $("btnRunSym").addEventListener("click", runSymmetrySimulation);
    ["symArea", "symOp", "symPhase", "symStep"].forEach((id) => $(id).addEventListener("change", runSymmetrySimulation));
    $("triMag").addEventListener("input", (e) => { $("triMagVal").textContent = Number(e.target.value).toFixed(1) + "%"; });
    $("triMag").addEventListener("change", runTriageSimulation);
    $("btnRunTriage").addEventListener("click", runTriageSimulation);
    ["triArea", "triScenario"].forEach((id) => $(id).addEventListener("change", runTriageSimulation));

    // Ingest dropzone & AI
    const dz = $("dropzone"), fi = $("fileInput");
    dz.addEventListener("click", () => fi.click());
    dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("dragover"); });
    dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
    dz.addEventListener("drop", (e) => { e.preventDefault(); dz.classList.remove("dragover"); handleFileUpload(e.dataTransfer.files[0]); });
    fi.addEventListener("change", () => { handleFileUpload(fi.files[0]); fi.value = ""; });
    $("btnDownloadTpl").addEventListener("click", downloadTemplate);
    $("btnRefreshDatasets").addEventListener("click", refreshDatasets);
    $("btnOpenAISettings").addEventListener("click", () => openDrawer("ai"));
    $("btnRunAI").addEventListener("click", runAIAnalysis);
    $("btnCopyAI").addEventListener("click", () => {
      const txt = $("aiOutputBox").innerText || "";
      navigator.clipboard && navigator.clipboard.writeText(txt).then(() => showToast("诊断报告已复制", "ok"));
    });

    // Drawer & Auth
    $("btnOpenSettings").addEventListener("click", () => openDrawer("appearance"));
    $("btnCloseDrawer").addEventListener("click", closeDrawer);
    $("drawerScrim").addEventListener("click", closeDrawer);
    document.querySelectorAll(".drawer-tab").forEach((b) => b.addEventListener("click", () => switchDrawerTab(b.dataset.dtab)));
    $("btnAuthTrigger").addEventListener("click", () => (state.user || !state.online ? openDrawer("account") : openLoginModal()));
    $("btnCloseLogin").addEventListener("click", closeLoginModal);
    $("loginForm").addEventListener("submit", doLogin);
    if ($("authModeSeg")) {
      $("authModeSeg").querySelectorAll(".seg-btn").forEach((b) => {
        b.addEventListener("click", () => {
          $("authModeSeg").querySelectorAll(".seg-btn").forEach((x) => x.classList.remove("active"));
          b.classList.add("active");
          state.authMode = b.dataset.authmode;
          const isReg = state.authMode === "register";
          if ($("regDisplayWrap")) $("regDisplayWrap").style.display = isReg ? "flex" : "none";
          if ($("btnAuthSubmit")) $("btnAuthSubmit").textContent = isReg ? "注册新账号并立即登录" : "登录进入本地运维模式";
          if (isReg && $("loginUser").value === "admin") { $("loginUser").value = ""; $("loginPass").value = ""; }
          if (!isReg && !$("loginUser").value) { $("loginUser").value = "admin"; $("loginPass").value = "GridLoss@2026"; }
          $("loginErrorBox").textContent = "";
        });
      });
    }
    if ($("aiLocalOnly")) {
      $("aiLocalOnly").addEventListener("change", () => {
        state.aiConfig.local_only_mode = $("aiLocalOnly").checked;
        syncAIConfigUI();
      });
    }
    $("runtimeChip").addEventListener("click", checkBackendAndSession);

    // Theme & Motion pickers
    document.querySelectorAll("[data-theme-pick]").forEach((b) => b.addEventListener("click", () => applyTheme(b.dataset.themePick)));
    document.querySelectorAll("[data-motion-pick]").forEach((b) => b.addEventListener("click", () => applyMotion(b.dataset.motionPick)));

    // AI Config panel
    $("aiPreset").addEventListener("change", (e) => {
      const p = AI_PRESETS[e.target.value];
      if (!p) return;
      $("aiProtocol").value = p.protocol;
      $("aiBaseUrl").value = p.base_url || "";
      $("aiModel").value = p.model || "";
      if ($("aiAuthHeader")) $("aiAuthHeader").value = "";
    });
    $("btnSaveAIKey").addEventListener("click", saveAIConfig);
    $("btnTestAIKey").addEventListener("click", testAIConnection);
    $("btnClearAIKey").addEventListener("click", clearAIConfig);

    // Admin create user & API Key issue
    $("btnCreateUser").addEventListener("click", async () => {
      try {
        await apiFetch("/api/v1/auth/users", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            username: $("newUsername").value.trim(),
            display_name: $("newDisplayName").value.trim(),
            password: $("newPassword").value,
            role: $("newRole").value
          })
        });
        $("newUsername").value = ""; $("newDisplayName").value = ""; $("newPassword").value = "";
        showToast("新维护账号已创建", "ok");
        refreshOrgUsers();
      } catch (e) { showToast(e.message, "err"); }
    });
    $("btnIssueApiKey").addEventListener("click", async () => {
      if (!state.online || !state.user) { showToast("请先登录后端账号", "err"); return; }
      try {
        const res = await apiFetch("/api/v1/auth/api-keys", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: $("newApiKeyName").value.trim() || "TTU接入终端", scope: "ingest,audit" })
        });
        const k = res.api_key_item;
        $("issuedKeyAlert").innerHTML = `<div class="verdict-banner safe">新凭证仅显示一次，请妥善保存：<br><code style="word-break:break-all;">${esc(k.api_key)}</code></div>`;
        $("newApiKeyName").value = "";
        refreshApiKeysAndLogs();
      } catch (e) { showToast(e.message, "err"); }
    });
    $("btnRefreshLogs").addEventListener("click", refreshApiKeysAndLogs);
    if ($("btnRefreshUsers")) $("btnRefreshUsers").addEventListener("click", refreshOrgUsers);
    if ($("btnRefreshAlerts")) $("btnRefreshAlerts").addEventListener("click", () => { refreshAlerts(); showToast("已刷新实时线损警报", "info"); });
    if ($("btnAlertBell")) $("btnAlertBell").addEventListener("click", () => {
      switchView("overview");
      const sec = $("alertHubSection");
      if (sec) sec.scrollIntoView({ behavior: "smooth", block: "center" });
    });

    // Keyboard shortcut Esc closes drawer/modal & async ECharts fallback reload
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { closeDrawer(); closeLoginModal(); }
    });
    window.addEventListener("gridcharts-ready", remountAllCharts);
  }

  async function init() {
    const hashParams = new URLSearchParams((location.hash || "").replace(/^#/, ""));
    applyTheme(hashParams.get("theme") || localStorage.getItem("gl_theme") || "frost");
    applyMotion(hashParams.get("motion") || localStorage.getItem("gl_motion") || "spring");
    populateSelects();
    bindEvents();
    syncAIConfigUI();
    moveNavIndicator(document.querySelector(".nav-btn.active"));
    await checkBackendAndSession();
    refreshAlerts();
    ensureOverviewCharts();
    runMeterSimulation();
    runSymmetrySimulation();
    runTriageSimulation();
    const initView = hashParams.get("view");
    if (initView && $("view-" + initView)) switchView(initView);
    const initDrawer = hashParams.get("drawer");
    if (initDrawer) openDrawer(initDrawer);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
