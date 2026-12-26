/* ============================================================================
 * GridCharts Pro — Apache ECharts 5 + ECharts-GL 2 专业 WebGL 3D/2D 渲染引擎
 * 特性：
 *   1. 真实 WebGL 3D 硬件渲染（真实三点布光、实体倒角、柔和阴影、抗锯齿与 360° 自由缩放旋转）
 *   2. 3D 立体柱状图（bar3D + 物理倒角 + 三维空间激光引导线 + 零标签遮挡）
 *   3. 3D 立体环饼图（ECharts-GL 参数方程超椭圆倒角光滑实体环盘 + 零切片条纹）
 *   4. 3D 立体误差地形曲面（Catmull-Rom 双三次平滑插值 55×45 科研级地形网格 + 峰值红宝石标注）
 *   5. 专业 ECharts 5 多系列衰减折线图、15 台区覆盖率跃迁图与 28h 日界示波器（均支持 3x 高清 PNG 导出）
 *   6. 5 款主题实时联动换肤，极端无库环境优雅降级
 * ============================================================================ */
(function (global) {
  "use strict";

  const FONT_STD = '"Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans SC", "Segoe UI", Arial, sans-serif';

  function escHtml(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function cssVar(name, fallback) {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }

  function hexToRgb(hex) {
    let h = (hex || "#0071E3").replace("#", "").trim();
    if (h.startsWith("rgb")) {
      const m = h.match(/\d+/g);
      return m ? [Number(m[0]), Number(m[1]), Number(m[2])] : [0, 113, 227];
    }
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    const n = parseInt(h, 16);
    if (Number.isNaN(n)) return [0, 113, 227];
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }

  function rgba(hex, alpha) {
    const [r, g, b] = hexToRgb(hex);
    return `rgba(${r},${g},${b},${alpha})`;
  }

  function getThemeColors() {
    const bg = cssVar("--bg-base", "#EEF2F7");
    const [br, bgc, bb] = hexToRgb(bg);
    const isDark = (0.299 * br + 0.587 * bgc + 0.114 * bb) < 128;
    return {
      isDark,
      bg,
      surface: cssVar("--surface-strong", isDark ? "#19202F" : "#FFFFFF"),
      surfaceSubtle: cssVar("--surface-subtle", isDark ? "#0F141E" : "#F6F8FC"),
      ink: cssVar("--ink", isDark ? "#F1F5F9" : "#111827"),
      ink2: cssVar("--ink-2", isDark ? "#A6B4C8" : "#475569"),
      ink3: cssVar("--ink-3", isDark ? "#7B89A0" : "#64748B"),
      accent: cssVar("--accent", isDark ? "#2997FF" : "#0071E3"),
      green: cssVar("--green", isDark ? "#34D399" : "#10B981"),
      amber: cssVar("--amber", isDark ? "#FBBF24" : "#D97706"),
      red: cssVar("--red", isDark ? "#F87171" : "#DC2626"),
      teal: cssVar("--teal", isDark ? "#2DD4BF" : "#0D9488"),
      purple: cssVar("--purple", isDark ? "#A78BFA" : "#6366F1"),
      border: cssVar("--border-strong", isDark ? "rgba(255,255,255,0.16)" : "rgba(15,23,42,0.14)"),
      grid: cssVar("--chart-grid", isDark ? "rgba(255,255,255,0.10)" : "rgba(15,23,42,0.08)")
    };
  }

  function isReducedMotion() {
    return document.documentElement.getAttribute("data-motion") === "reduced" ||
      (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function hasECharts() {
    return typeof global.echarts !== "undefined" && typeof global.echarts.init === "function";
  }

  function ensureHost(el) {
    if (!el) return null;
    if (el.tagName && el.tagName.toLowerCase() === "canvas") {
      return el.parentElement || el;
    }
    return el;
  }

  function baseTooltipStyle(th) {
    return {
      backgroundColor: th.isDark ? "rgba(17, 23, 36, 0.94)" : "rgba(255, 255, 255, 0.96)",
      borderColor: th.border,
      borderWidth: 1,
      padding: [10, 14],
      textStyle: {
        color: th.ink,
        fontFamily: FONT_STD,
        fontSize: 12.5
      },
      extraCssText: "border-radius: 10px; box-shadow: 0 12px 32px rgba(15,23,42,0.18); backdrop-filter: blur(12px);"
    };
  }

  function saveImageToolbox(th, filename, opts) {
    const withZoom = Boolean(opts && opts.zoom);
    const feature = {};
    if (withZoom) {
      feature.dataZoom = {
        title: { zoom: "框选区域放大", back: "还原上一步缩放" },
        yAxisIndex: false
      };
      feature.restore = {
        title: "复位缩放视图"
      };
    }
    feature.saveAsImage = {
      title: "导出 3x 高清科研图",
      name: filename,
      pixelRatio: 3,
      backgroundColor: th.surface
    };
    return {
      right: 10,
      top: 6,
      itemSize: 13.5,
      itemGap: 9,
      iconStyle: {
        borderColor: th.ink3
      },
      emphasis: {
        iconStyle: {
          borderColor: th.accent
        }
      },
      feature
    };
  }

  function initChartInstance(el) {
    const host = ensureHost(el);
    if (!host || !hasECharts()) return null;
    const existing = global.echarts.getInstanceByDom(host);
    if (existing) existing.dispose();
    const chart = global.echarts.init(host, null, { renderer: "canvas" });
    return { host, chart };
  }

  function attachResize(host, chart) {
    let timer = null;
    const doResize = () => {
      if (!chart || chart.isDisposed()) return;
      if (host.clientWidth > 20 && host.clientHeight > 20) {
        chart.resize();
      }
    };
    const ro = new ResizeObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(doResize, 40);
    });
    ro.observe(host);
    return {
      resize: doResize,
      disconnect: () => {
        clearTimeout(timer);
        ro.disconnect();
      }
    };
  }

  function renderFallbackNotice(el, title) {
    const host = ensureHost(el);
    if (!host) return { update() {}, setTheme() {}, setMode() {}, setAutoSpin() {}, resetView() {}, resize() {}, destroy() {} };
    host.innerHTML = `<div style="height:100%;display:flex;align-items:center;justify-content:center;color:var(--ink-3);font-size:13px;padding:18px;text-align:center;">正在加载专业 WebGL 渲染引擎（${title}）… 请确认 vendor/echarts.min.js 与 vendor/echarts-gl.min.js 可访问。</div>`;
    return { update() {}, setTheme() {}, setMode() {}, setAutoSpin() {}, resetView() {}, resize() {}, destroy() {} };
  }

  // Catmull-Rom 1D 插值（带边界自然延拓，用于高质量科研 3D 曲面加密）
  function catmullRom1D(arr, t) {
    const n = arr.length;
    if (n <= 1) return arr[0] || 0;
    const x = Math.max(0, Math.min(n - 1, t));
    const i = Math.min(n - 2, Math.floor(x));
    const u = x - i;
    const p0 = i > 0 ? arr[i - 1] : (2 * arr[0] - arr[1]);
    const p1 = arr[i];
    const p2 = arr[i + 1];
    const p3 = i + 2 < n ? arr[i + 2] : (2 * arr[n - 1] - arr[n - 2]);
    const u2 = u * u, u3 = u2 * u;
    return 0.5 * (
      (2 * p1) +
      (-p0 + p2) * u +
      (2 * p0 - 5 * p1 + 4 * p2 - p3) * u2 +
      (-p0 + 3 * p1 - 3 * p2 + p3) * u3
    );
  }

  function bicubicSample(grid, uNorm, vNorm) {
    const ny = grid.length;
    const nx = grid[0].length;
    const yPos = uNorm * (ny - 1);
    const xPos = vNorm * (nx - 1);
    const rowInterp = [];
    for (let r = 0; r < ny; r++) {
      rowInterp.push(catmullRom1D(grid[r], xPos));
    }
    return Math.max(0, catmullRom1D(rowInterp, yPos));
  }

  // =========================================================================
  // 1. 3D 立体柱状图 (ECharts-GL bar3D · 物理倒角 + 柔和阴影 + 零标签遮挡)
  // =========================================================================
  function mountBar3D(el, data) {
    const inst = initChartInstance(el);
    if (!inst) return renderFallbackNotice(el, "3D 立体柱状图");
    const { host, chart } = inst;
    let curData = data;
    let autoSpin = false;
    let zoomScale = 1.0;
    const defView = { alpha: 24, beta: 36, distance: 255, center: [6, 2, 0] };

    function shortXLabel(s) {
      if (!s) return "";
      if (s.includes("E8")) return "原 E8";
      return s.replace(/^Mode\s+/i, "");
    }

    function shortYLabel(s) {
      if (!s) return "";
      if (s.includes("普通")) return "普通用户";
      if (s.includes("产消")) return "光伏产消者";
      if (s.includes("OPSD") || s.includes("德国")) return "德国 OPSD";
      return s;
    }

    function curDistance() {
      return Math.round(defView.distance / zoomScale);
    }

    function buildOption() {
      const th = getThemeColors();
      const xCats = curData.x_categories || [];
      const yCats = curData.y_categories || [];
      const mat = curData.matrix || [];
      const seriesColors = th.isDark
        ? ["#38BDF8", "#10B981", "#F59E0B"]
        : ["#2563EB", "#059669", "#D97706"];

      // 拆分为 3 个独立 bar3D 系列，支持图例点击显隐与高对比色彩区分
      const series = yCats.map((yName, yi) => {
        const pts = mat
          .filter((item) => item[1] === yi)
          .map(([xi, yIdx, val]) => ({
            value: [xi, yIdx, Number(val)],
            itemStyle: { color: seriesColors[yi % seriesColors.length] }
          }));
        return {
          name: yName,
          type: "bar3D",
          data: pts,
          shading: "lambert",
          bevelSize: 0.28,
          bevelSmoothness: 3,
          barSize: [13, 13],
          itemStyle: {
            color: seriesColors[yi % seriesColors.length],
            opacity: 0.96
          },
          label: { show: false },
          emphasis: {
            label: {
              show: true,
              distance: 4,
              formatter: (p) => `${Number(p.value[2]).toFixed(2)}%`,
              textStyle: {
                fontSize: 12.5,
                fontWeight: 700,
                fontFamily: FONT_STD,
                color: th.ink,
                backgroundColor: th.isDark ? "rgba(15,23,42,0.88)" : "rgba(255,255,255,0.92)",
                borderColor: seriesColors[yi % seriesColors.length],
                borderWidth: 1,
                borderRadius: 6,
                padding: [3, 7]
              }
            },
            itemStyle: {
              color: seriesColors[yi % seriesColors.length],
              opacity: 1
            }
          }
        };
      });

      return {
        backgroundColor: "transparent",
        animation: !isReducedMotion(),
        animationDurationUpdate: 450,
        toolbox: saveImageToolbox(th, "GridLoss_3D_降频策略净省率矩阵"),
        legend: {
          top: 8,
          left: 14,
          right: 48,
          itemWidth: 11,
          itemHeight: 11,
          itemGap: 16,
          icon: "roundRect",
          textStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11.5, fontWeight: 500 }
        },
        tooltip: Object.assign({}, baseTooltipStyle(th), {
          formatter: (params) => {
            const v = params.value || [0, 0, 0];
            const xName = xCats[v[0]] || "";
            const yName = yCats[v[1]] || params.seriesName || "";
            const e8Row = mat.find((m) => m[0] === 0 && m[1] === v[1]);
            const gain = e8Row ? (Number(v[2]) - Number(e8Row[2])) : 0;
            const gainStr = v[0] === 0
              ? "对比基准"
              : `${gain >= 0 ? "+" : ""}${gain.toFixed(2)} pp`;
            return [
              `<div style="font-weight:700;margin-bottom:5px;">${escHtml(xName)} · ${escHtml(yName)}</div>`,
              `<div style="display:flex;justify-content:space-between;gap:16px;"><span>实测净省点数率</span><strong style="font-variant-numeric:tabular-nums;color:${escHtml(params.color)};">${Number(v[2]).toFixed(2)}%</strong></div>`,
              `<div style="display:flex;justify-content:space-between;gap:16px;margin-top:2px;"><span>较原研究 E8 增益</span><strong style="font-variant-numeric:tabular-nums;">${gainStr}</strong></div>`,
              `<div style="margin-top:4px;font-size:11px;color:${th.ink3};">约束口径：δ = 2.0% 留出期全量实测</div>`
            ].join("");
          }
        }),
        xAxis3D: {
          type: "category",
          name: "",
          data: xCats,
          axisLine: { lineStyle: { color: th.border, width: 1.2 } },
          axisLabel: {
            color: th.ink2,
            fontFamily: FONT_STD,
            fontSize: 10.5,
            interval: 0,
            margin: 12,
            formatter: shortXLabel
          },
          splitLine: { lineStyle: { color: th.grid } }
        },
        yAxis3D: {
          type: "category",
          name: "",
          data: yCats,
          axisLine: { lineStyle: { color: th.border, width: 1.2 } },
          axisLabel: {
            color: th.ink2,
            fontFamily: FONT_STD,
            fontSize: 10.5,
            interval: 0,
            margin: 12,
            formatter: shortYLabel
          },
          splitLine: { lineStyle: { color: th.grid } }
        },
        zAxis3D: {
          type: "value",
          name: "净省率(%)",
          min: 0,
          max: 100,
          interval: 25,
          nameGap: 26,
          nameTextStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11, fontWeight: 600 },
          axisLine: { lineStyle: { color: th.border, width: 1.2 } },
          axisLabel: { color: th.ink3, fontFamily: FONT_STD, fontSize: 10.5, margin: 10, formatter: (v) => (v === 0 ? "" : `${v}%`) },
          splitLine: { lineStyle: { color: th.grid } }
        },
        grid3D: {
          top: 24,
          bottom: 14,
          boxWidth: 124,
          boxDepth: 68,
          boxHeight: 62,
          environment: "none",
          axisPointer: {
            show: true,
            lineStyle: { color: th.accent, width: 1.2 }
          },
          light: {
            main: {
              intensity: th.isDark ? 1.05 : 1.00,
              shadow: true,
              shadowQuality: "high",
              alpha: 42,
              beta: 35
            },
            ambient: {
              intensity: th.isDark ? 0.36 : 0.46
            }
          },
          viewControl: {
            projection: "perspective",
            alpha: defView.alpha,
            beta: defView.beta,
            distance: curDistance(),
            minDistance: 120,
            maxDistance: 340,
            minAlpha: 8,
            maxAlpha: 72,
            center: defView.center,
            autoRotate: autoSpin,
            autoRotateSpeed: 9,
            autoRotateAfterStill: 1.5,
            damping: 0.84
          }
        },
        series
      };
    }

    function apply(notMerge = true) {
      if (chart.isDisposed()) return;
      chart.setOption(buildOption(), notMerge);
    }

    const rs = attachResize(host, chart);
    apply(true);

    return {
      update(nd) { curData = nd; apply(true); },
      setTheme() { apply(true); },
      setAutoSpin(on) {
        autoSpin = Boolean(on);
        chart.setOption({ grid3D: { viewControl: { autoRotate: autoSpin } } });
      },
      zoom(dir) {
        if (dir === 0) zoomScale = 1.0;
        else zoomScale = Math.max(0.70, Math.min(1.45, Number((zoomScale + dir * 0.12).toFixed(2))));
        chart.setOption({ grid3D: { viewControl: { distance: curDistance() } } });
        return Math.round(zoomScale * 100);
      },
      getZoomPct() { return Math.round(zoomScale * 100); },
      resetView() {
        zoomScale = 1.0;
        chart.setOption({
          grid3D: { viewControl: { alpha: defView.alpha, beta: defView.beta, distance: defView.distance, center: defView.center } }
        });
        return 100;
      },
      resize() { rs.resize(); },
      destroy() { rs.disconnect(); if (!chart.isDisposed()) chart.dispose(); }
    };
  }

  // =========================================================================
  // 2. 3D 立体环饼图 (ECharts-GL parametric surface · 纤薄精密倒角环盘 + 全息底环 + 中心 KPI)
  // =========================================================================
  function mountPie3D(el, data) {
    const inst = initChartInstance(el);
    if (!inst) return renderFallbackNotice(el, "3D 立体环饼图");
    const { host, chart } = inst;
    let curData = data;
    let mode = "mode_a";
    let autoSpin = false;
    const defView = { alpha: 27, beta: -18, distance: 126 };

    function signedPow(val, exp) {
      return val === 0 ? 0 : (val > 0 ? 1 : -1) * Math.pow(Math.abs(val), exp);
    }

    // 构造无缝闭合的纤薄超椭圆倒角 3D 环形扇区（杜绝厚轮胎感与切片条纹）
    function makeBeveledSectorEquation(startRad, endRad, rIn, rOut, height, radialOffset, zBase) {
      const rMid = (rIn + rOut) * 0.5;
      const halfW = (rOut - rIn) * 0.5;
      const halfH = height * 0.5;
      const zCenter = (zBase || 0) + halfH;
      const midAngle = (startRad + endRad) * 0.5;
      const dx = Math.cos(midAngle) * radialOffset;
      const dy = Math.sin(midAngle) * radialOffset;
      const eps = 0.004;
      const stepsU = Math.max(28, Math.ceil((endRad - startRad) / (Math.PI / 56)));
      const stepU = (endRad - startRad) / stepsU;

      return {
        u: { min: startRad - eps, max: endRad + eps, step: stepU },
        v: { min: -Math.PI, max: Math.PI, step: Math.PI / 20 },
        x(u, v) {
          if (u <= startRad - eps * 0.5) return Math.cos(startRad) * rMid + dx;
          if (u >= endRad + eps * 0.5) return Math.cos(endRad) * rMid + dx;
          const uc = Math.max(startRad, Math.min(endRad, u));
          const r = rMid + halfW * signedPow(Math.cos(v), 0.28);
          return Math.cos(uc) * r + dx;
        },
        y(u, v) {
          if (u <= startRad - eps * 0.5) return Math.sin(startRad) * rMid + dy;
          if (u >= endRad + eps * 0.5) return Math.sin(endRad) * rMid + dy;
          const uc = Math.max(startRad, Math.min(endRad, u));
          const r = rMid + halfW * signedPow(Math.cos(v), 0.28);
          return Math.sin(uc) * r + dy;
        },
        z(u, v) {
          if (u <= startRad - eps * 0.5 || u >= endRad + eps * 0.5) return zCenter;
          return zCenter + halfH * signedPow(Math.sin(v), 0.28);
        }
      };
    }

    // 底部极细全息投影底座圆环，增加 3D 悬浮科技质感
    function makeHaloRingEquation(rIn, rOut, zLevel) {
      const rMid = (rIn + rOut) * 0.5;
      const halfW = (rOut - rIn) * 0.5;
      return {
        u: { min: 0, max: Math.PI * 2, step: Math.PI / 48 },
        v: { min: -1, max: 1, step: 1 },
        x: (u, v) => Math.cos(u) * (rMid + halfW * v),
        y: (u, v) => Math.sin(u) * (rMid + halfW * v),
        z: () => zLevel
      };
    }

    function buildOption() {
      const th = getThemeColors();
      const isLegacy = mode === "legacy";
      const rawSlices = (isLegacy && curData.legacy_e8_slices) ? curData.legacy_e8_slices : (curData.slices || []);
      const slices = rawSlices.filter((s) => Number(s.value) > 0).map((s, idx) => {
        // 升级为高级低饱和科研配色，替换刺眼荧光色
        let col = s.color;
        if (!isLegacy) {
          col = idx === 0
            ? (th.isDark ? "#0EA5E9" : "#0284C7")
            : (th.isDark ? "#F59E0B" : "#EA580C");
        } else {
          col = idx === 0
            ? (th.isDark ? "#10B981" : "#059669")
            : (th.isDark ? "#F43F5E" : "#DC2626");
        }
        return Object.assign({}, s, { color: col });
      });
      const zeroSlices = rawSlices.filter((s) => Number(s.value) <= 0);
      const total = slices.reduce((a, s) => a + Number(s.value), 0) || 100;

      const gap = slices.length > 1 ? 0.055 : 0;
      let cursor = Math.PI * 0.12;
      const series = [];

      // 1) 悬浮全息基座细环（外圈 + 内圈）
      series.push({
        name: "_halo_outer",
        type: "surface",
        parametric: true,
        silent: true,
        wireframe: { show: false },
        shading: "color",
        itemStyle: {
          color: th.isDark ? "rgba(56, 189, 248, 0.22)" : "rgba(2, 132, 199, 0.14)"
        },
        parametricEquation: makeHaloRingEquation(1.13, 1.17, -0.06)
      });
      series.push({
        name: "_halo_inner",
        type: "surface",
        parametric: true,
        silent: true,
        wireframe: { show: false },
        shading: "color",
        itemStyle: {
          color: th.isDark ? "rgba(148, 163, 184, 0.16)" : "rgba(15, 23, 42, 0.07)"
        },
        parametricEquation: makeHaloRingEquation(0.46, 0.49, -0.05)
      });

      // 2) 主体 3D 纤薄精密倒角环盘扇区
      slices.forEach((s, idx) => {
        const ratio = Number(s.value) / total;
        const span = ratio * Math.PI * 2;
        const startRad = cursor + gap * 0.5;
        const endRad = cursor + Math.max(span - gap * 0.5, 0.08);
        cursor += span;

        const isHighlight = idx === 1;
        const h = isHighlight ? 0.26 : 0.18;
        const offset = isHighlight ? 0.09 : 0.0;
        const zBase = isHighlight ? 0.02 : 0.0;

        series.push({
          name: `${s.name} (${Number(s.value).toFixed(2)}%)`,
          type: "surface",
          parametric: true,
          wireframe: { show: false },
          shading: "lambert",
          itemStyle: {
            color: s.color,
            opacity: 0.96
          },
          parametricEquation: makeBeveledSectorEquation(startRad, endRad, 0.56, 1.06, h, offset, zBase)
        });
      });

      const heroSlice = isLegacy ? (slices[1] || slices[0]) : slices[0];
      const subSlice = isLegacy ? slices[0] : (slices[1] || null);
      const heroVal = heroSlice ? `${Number(heroSlice.value).toFixed(2)}%` : "";
      const heroSub = isLegacy ? "原 E8 全天盲回退占比（含大量云遮误触发）" : "粗档直接放行 · 白天云遮误触发 0.00%";
      const heroColor = isLegacy ? (th.isDark ? "#FB7185" : "#DC2626") : (th.isDark ? "#38BDF8" : "#0284C7");
      const subVal = subSlice ? `${Number(subSlice.value).toFixed(2)}%` : "";
      const subLabel = isLegacy ? "原 E8 粗档放行占比" : "精准日界触发 15min 补发";
      const subColor = subSlice ? subSlice.color : th.amber;

      return {
        backgroundColor: "transparent",
        animation: !isReducedMotion(),
        toolbox: saveImageToolbox(th, `GridLoss_3D_分流结构_${mode}`),
        title: [
          {
            text: heroVal,
            subtext: heroSub,
            left: 18,
            top: 10,
            itemGap: 4,
            textStyle: {
              color: heroColor,
              fontFamily: FONT_STD,
              fontSize: 28,
              fontWeight: 700
            },
            subtextStyle: {
              color: th.ink2,
              fontFamily: FONT_STD,
              fontSize: 11.5,
              fontWeight: 500
            }
          },
          {
            text: subVal,
            subtext: subLabel,
            right: 48,
            top: 12,
            textAlign: "right",
            itemGap: 4,
            textStyle: {
              color: subColor,
              fontFamily: FONT_STD,
              fontSize: 20,
              fontWeight: 700
            },
            subtextStyle: {
              color: th.ink3,
              fontFamily: FONT_STD,
              fontSize: 11
            }
          }
        ],
        legend: {
          bottom: 10,
          left: "center",
          itemWidth: 11,
          itemHeight: 11,
          itemGap: 20,
          icon: "circle",
          data: slices.map((s) => `${s.name} (${Number(s.value).toFixed(2)}%)`),
          textStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11.5, fontWeight: 500 }
        },
        tooltip: Object.assign({}, baseTooltipStyle(th), {
          formatter: (params) => {
            const matched = slices.find((s) => `${s.name} (${Number(s.value).toFixed(2)}%)` === params.seriesName);
            if (!matched) return "";
            return [
              `<div style="font-weight:700;margin-bottom:4px;">${isLegacy ? "原研究 E8 盲回退结构" : "Mode A-60 精确日界分流"}</div>`,
              `<div style="display:flex;justify-content:space-between;gap:14px;"><span>${escHtml(matched.name)}</span><strong style="color:${escHtml(matched.color)};font-variant-numeric:tabular-nums;">${Number(matched.value).toFixed(2)}%</strong></div>`,
              `<div style="margin-top:4px;font-size:11px;color:${th.ink3};">实测样本量：69,257 中国光伏产消户-日</div>`
            ].join("");
          }
        }),
        xAxis3D: { min: -1.35, max: 1.35 },
        yAxis3D: { min: -1.35, max: 1.35 },
        zAxis3D: { min: -0.15, max: 0.9 },
        grid3D: {
          show: false,
          top: 52,
          bottom: 42,
          boxWidth: 106,
          boxDepth: 106,
          boxHeight: 34,
          environment: "none",
          light: {
            main: {
              intensity: th.isDark ? 1.08 : 0.98,
              shadow: true,
              shadowQuality: "high",
              alpha: 42,
              beta: 34
            },
            ambient: {
              intensity: th.isDark ? 0.36 : 0.48
            }
          },
          viewControl: {
            projection: "perspective",
            alpha: defView.alpha,
            beta: defView.beta,
            distance: 140,
            minDistance: 95,
            maxDistance: 230,
            minAlpha: 12,
            maxAlpha: 68,
            center: [0, -10, 0],
            autoRotate: autoSpin,
            autoRotateSpeed: 10,
            damping: 0.86
          }
        },
        series
      };
    }

    function apply(notMerge = true) {
      if (chart.isDisposed()) return;
      chart.setOption(buildOption(), notMerge);
    }

    const rs = attachResize(host, chart);
    apply(true);

    return {
      update(nd) { curData = nd; apply(true); },
      setMode(m) { mode = m; apply(true); },
      setTheme() { apply(true); },
      setAutoSpin(on) {
        autoSpin = Boolean(on);
        chart.setOption({ grid3D: { viewControl: { autoRotate: autoSpin } } });
      },
      resetView() {
        chart.setOption({
          grid3D: { viewControl: { alpha: defView.alpha, beta: defView.beta, distance: 140, center: [0, -10, 0] } }
        });
      },
      resize() { rs.resize(); },
      destroy() { rs.disconnect(); if (!chart.isDisposed()) chart.dispose(); }
    };
  }

  // =========================================================================
  // 3. 3D 立体误差地形曲面图 (ECharts-GL surface · 双三次平滑加密 + 峰值红宝石标注)
  // =========================================================================
  function mountSurface3D(el, data) {
    const inst = initChartInstance(el);
    if (!inst) return renderFallbackNotice(el, "3D 立体误差曲面图");
    const { host, chart } = inst;
    let curData = data;
    let autoSpin = false;
    let zoomScale = 1.0;
    const defView = { alpha: 24, beta: 42, distance: 306, center: [2, 8, 0] };

    function curDistance() {
      return Math.round(defView.distance / zoomScale);
    }

    function buildOption() {
      const th = getThemeColors();
      const grid = curData.grid || [[1, 2], [3, 4]];
      const xInts = curData.x_intervals_min || [30, 60, 120, 240];
      const yGrps = curData.y_groups || [];
      const ny = grid.length;
      const nx = grid[0].length;

      let maxVal = 0, peakRow = ny - 1, peakCol = nx - 1;
      grid.forEach((row, ri) => row.forEach((v, ci) => {
        if (v > maxVal) { maxVal = v; peakRow = ri; peakCol = ci; }
      }));
      const zCeil = Math.ceil(maxVal / 4) * 4;

      // 双三次加密为 45 × 55 平滑三维曲面，消除锯齿马赛克
      const xSteps = 44;
      const ySteps = 54;
      const surfacePts = [];
      for (let yi = 0; yi <= ySteps; yi++) {
        const uNorm = yi / ySteps;
        const yCoord = uNorm * (ny - 1);
        for (let xi = 0; xi <= xSteps; xi++) {
          const vNorm = xi / xSteps;
          const xCoord = vNorm * (nx - 1);
          const zVal = bicubicSample(grid, uNorm, vNorm);
          surfacePts.push([Number(xCoord.toFixed(4)), Number(yCoord.toFixed(4)), Number(zVal.toFixed(3))]);
        }
      }

      // 原始 6 × 4 实测采样锚点（悬停可精准读出表 6-1 原值）
      const anchorPts = [];
      for (let ri = 0; ri < ny; ri++) {
        for (let ci = 0; ci < nx; ci++) {
          anchorPts.push({
            value: [ci, ri, Number(grid[ri][ci])],
            isPeak: ri === peakRow && ci === peakCol
          });
        }
      }

      return {
        backgroundColor: "transparent",
        animation: !isReducedMotion(),
        toolbox: saveImageToolbox(th, "GridLoss_3D_误差地形曲面"),
        tooltip: Object.assign({}, baseTooltipStyle(th), {
          formatter: (params) => {
            const v = params.value || [0, 0, 0];
            const xi = Math.max(0, Math.min(nx - 1, Math.round(v[0])));
            const yi = Math.max(0, Math.min(ny - 1, Math.round(v[1])));
            const exact = grid[yi][xi];
            return [
              `<div style="font-weight:700;margin-bottom:5px;">${escHtml(yGrps[yi] || "")} · ${escHtml(xInts[xi])} min 档</div>`,
              `<div style="display:flex;justify-content:space-between;gap:14px;"><span>实测复合梯形 P95 误差</span><strong style="color:${th.red};font-variant-numeric:tabular-nums;">${Number(exact).toFixed(3)}%</strong></div>`,
              `<div style="display:flex;justify-content:space-between;gap:14px;margin-top:2px;"><span>曲面插值高度</span><strong style="font-variant-numeric:tabular-nums;">${Number(v[2]).toFixed(2)}%</strong></div>`
            ].join("");
          }
        }),
        visualMap: {
          show: true,
          dimension: 2,
          min: 0.3,
          max: Math.max(maxVal, 16),
          calculable: false,
          orient: "horizontal",
          left: 16,
          top: 8,
          itemWidth: 11,
          itemHeight: 118,
          text: [`${maxVal.toFixed(1)}%`, "0.4%"],
          textStyle: { color: th.ink3, fontFamily: FONT_STD, fontSize: 10.5 },
          inRange: {
            color: ["#10B981", "#06B6D4", "#3B82F6", "#F59E0B", "#F97316", "#E11D48"]
          }
        },
        xAxis3D: {
          type: "value",
          name: "",
          min: 0,
          max: nx - 1,
          interval: 1,
          axisLine: { lineStyle: { color: th.border, width: 1.2 } },
          axisLabel: {
            color: th.ink2,
            fontFamily: FONT_STD,
            fontSize: 10.5,
            margin: 12,
            formatter: (val) => {
              const i = Math.round(val);
              return xInts[i] !== undefined ? `${xInts[i]}m` : "";
            }
          },
          splitLine: { lineStyle: { color: th.grid } }
        },
        yAxis3D: {
          type: "value",
          name: "",
          min: 0,
          max: ny - 1,
          interval: 1,
          axisLine: { lineStyle: { color: th.border, width: 1.2 } },
          axisLabel: {
            color: th.ink2,
            fontFamily: FONT_STD,
            fontSize: 10,
            margin: 20,
            formatter: (val) => {
              const i = Math.round(val);
              return (yGrps[i] || "").replace(" ", "·");
            }
          },
          splitLine: { lineStyle: { color: th.grid } }
        },
        zAxis3D: {
          type: "value",
          name: "误差(%)",
          min: 0,
          max: Math.max(zCeil, 16),
          interval: 4,
          nameGap: 32,
          nameTextStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11, fontWeight: 600 },
          axisLine: { lineStyle: { color: th.border, width: 1.2 } },
          axisLabel: { color: th.ink3, fontFamily: FONT_STD, fontSize: 10.5, margin: 11, formatter: (v) => (v === 0 ? "" : `${v}%`) },
          splitLine: { lineStyle: { color: th.grid } }
        },
        grid3D: {
          top: 14,
          bottom: 18,
          boxWidth: 98,
          boxDepth: 118,
          boxHeight: 60,
          environment: "none",
          axisPointer: {
            show: true,
            lineStyle: { color: th.accent, width: 1.1 }
          },
          light: {
            main: {
              intensity: th.isDark ? 1.12 : 1.05,
              shadow: true,
              shadowQuality: "high",
              alpha: 44,
              beta: 36
            },
            ambient: {
              intensity: th.isDark ? 0.42 : 0.56
            }
          },
          viewControl: {
            projection: "perspective",
            alpha: defView.alpha,
            beta: defView.beta,
            distance: curDistance(),
            minDistance: 135,
            maxDistance: 360,
            minAlpha: 10,
            maxAlpha: 72,
            center: defView.center,
            autoRotate: autoSpin,
            autoRotateSpeed: 8,
            damping: 0.85
          }
        },
        series: [
          {
            name: "复合梯形 P95 误差曲面",
            type: "surface",
            shading: "lambert",
            data: surfacePts,
            dataShape: [ySteps + 1, xSteps + 1],
            wireframe: {
              show: true,
              lineStyle: {
                color: th.isDark ? "rgba(255,255,255,0.16)" : "rgba(255,255,255,0.34)",
                width: 0.65
              }
            },
            itemStyle: { opacity: 0.95 }
          },
          {
            name: "实测网格锚点",
            type: "scatter3D",
            symbol: "circle",
            symbolSize: (val, params) => (params && params.data && params.data.isPeak ? 12 : 5),
            data: anchorPts.map((pt) => ({
              value: pt.value,
              isPeak: pt.isPeak,
              itemStyle: pt.isPeak
                ? { color: "#E11D48", borderColor: "#FFFFFF", borderWidth: 2 }
                : { color: th.isDark ? "rgba(255,255,255,0.75)" : "rgba(15,23,42,0.45)", opacity: 0.8 },
              label: pt.isPeak
                ? {
                    show: true,
                    position: "top",
                    distance: 8,
                    formatter: `峰值 ${maxVal.toFixed(2)}%`,
                    textStyle: {
                      color: "#FFFFFF",
                      fontSize: 11.5,
                      fontWeight: 700,
                      fontFamily: FONT_STD,
                      backgroundColor: "#E11D48",
                      borderColor: "#FFFFFF",
                      borderWidth: 1,
                      borderRadius: 6,
                      padding: [4, 8]
                    }
                  }
                : { show: false }
            }))
          }
        ]
      };
    }

    function apply(notMerge = true) {
      if (chart.isDisposed()) return;
      chart.setOption(buildOption(), notMerge);
    }

    const rs = attachResize(host, chart);
    apply(true);

    return {
      update(nd) { curData = nd; apply(true); },
      setTheme() { apply(true); },
      setAutoSpin(on) {
        autoSpin = Boolean(on);
        chart.setOption({ grid3D: { viewControl: { autoRotate: autoSpin } } });
      },
      zoom(dir) {
        if (dir === 0) zoomScale = 1.0;
        else zoomScale = Math.max(0.70, Math.min(1.45, Number((zoomScale + dir * 0.12).toFixed(2))));
        chart.setOption({ grid3D: { viewControl: { distance: curDistance() } } });
        return Math.round(zoomScale * 100);
      },
      getZoomPct() { return Math.round(zoomScale * 100); },
      resetView() {
        zoomScale = 1.0;
        chart.setOption({
          grid3D: { viewControl: { alpha: defView.alpha, beta: defView.beta, distance: defView.distance, center: defView.center } }
        });
        return 100;
      },
      resize() { rs.resize(); },
      destroy() { rs.disconnect(); if (!chart.isDisposed()) chart.dispose(); }
    };
  }

  // =========================================================================
  // 4. 多系列平滑交互折线图 (ECharts 5 · 渐变柔光 + 完整刻度零裁切)
  // =========================================================================
  function mountMultiLine(el, data) {
    const inst = initChartInstance(el);
    if (!inst) return renderFallbackNotice(el, "多系列折线图");
    const { host, chart } = inst;
    let curData = data;

    function buildOption() {
      const th = getThemeColors();
      const labels = curData.x_labels || [];
      const series = curData.series || [];
      const palette = th.isDark
        ? ["#38BDF8", "#34D399", "#FBBF24"]
        : ["#0071E3", "#10B981", "#E67E22"];

      return {
        backgroundColor: "transparent",
        animation: !isReducedMotion(),
        toolbox: saveImageToolbox(th, "GridLoss_跨日Telescoping衰减曲线", { zoom: true }),
        color: palette,
        legend: {
          top: 8,
          left: 14,
          right: 92,
          icon: "roundRect",
          itemWidth: 14,
          itemHeight: 4,
          itemGap: 18,
          textStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 12 }
        },
        tooltip: Object.assign({}, baseTooltipStyle(th), {
          trigger: "axis",
          axisPointer: {
            type: "line",
            lineStyle: { color: th.ink3, width: 1.2, type: "dashed" }
          },
          formatter: (items) => {
            if (!items || !items.length) return "";
            const title = `多日滑动核算窗口：${items[0].axisValue}`;
            const rows = items.map((it) => (
              `<div style="display:flex;justify-content:space-between;gap:16px;margin-top:3px;">` +
              `<span>${it.marker}${it.seriesName}</span>` +
              `<strong style="font-variant-numeric:tabular-nums;">${Number(it.value).toFixed(4)}%</strong></div>`
            )).join("");
            return `<div style="font-weight:700;margin-bottom:4px;">${title}</div>${rows}`;
          }
        }),
        grid: {
          top: 46,
          left: 56,
          right: 28,
          bottom: 34
        },
        xAxis: {
          type: "category",
          boundaryGap: false,
          data: labels,
          axisLine: { lineStyle: { color: th.border } },
          axisTick: { show: false },
          axisLabel: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11.5, margin: 12 }
        },
        yAxis: {
          type: "value",
          axisLine: { show: false },
          axisTick: { show: false },
          splitLine: { lineStyle: { color: th.grid, type: "dashed" } },
          axisLabel: {
            color: th.ink3,
            fontFamily: FONT_STD,
            fontSize: 11,
            formatter: (v) => `${Number(v).toFixed(2)}%`
          }
        },
        series: series.map((s, si) => {
          const col = palette[si % palette.length];
          return {
            name: s.name,
            type: "line",
            smooth: 0.28,
            symbol: "circle",
            symbolSize: 7,
            showSymbol: true,
            data: s.values,
            lineStyle: { width: 2.6, color: col },
            itemStyle: { color: col, borderColor: th.surface, borderWidth: 2 },
            areaStyle: {
              color: new global.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: rgba(col, th.isDark ? 0.26 : 0.18) },
                { offset: 1, color: rgba(col, 0.0) }
              ])
            },
            emphasis: { focus: "series" }
          };
        })
      };
    }

    function apply(notMerge = true) {
      if (chart.isDisposed()) return;
      chart.setOption(buildOption(), notMerge);
    }

    const rs = attachResize(host, chart);
    apply(true);

    return {
      update(nd) { curData = nd; apply(true); },
      setTheme() { apply(true); },
      resize() { rs.resize(); },
      destroy() { rs.disconnect(); if (!chart.isDisposed()) chart.dispose(); }
    };
  }

  // =========================================================================
  // 5. 15 台区静态 vs 动态覆盖对比柱状图 (ECharts 5)
  // =========================================================================
  function mountAreaCoverage(el, rows) {
    const inst = initChartInstance(el);
    if (!inst) return renderFallbackNotice(el, "15 台区覆盖率跃迁图");
    const { host, chart } = inst;
    let curRows = rows || [];

    function buildOption() {
      const th = getThemeColors();
      const areas = curRows.map((r) => r.area);
      return {
        backgroundColor: "transparent",
        animation: !isReducedMotion(),
        toolbox: saveImageToolbox(th, "GridLoss_15台区动态置信带覆盖率"),
        legend: {
          top: 8,
          left: 14,
          itemWidth: 11,
          itemHeight: 11,
          itemGap: 16,
          textStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11.5 }
        },
        tooltip: Object.assign({}, baseTooltipStyle(th), {
          trigger: "axis",
          axisPointer: { type: "shadow" },
          formatter: (items) => {
            if (!items || !items.length) return "";
            const row = curRows[items[0].dataIndex];
            return [
              `<div style="font-weight:700;margin-bottom:4px;">台区 ${row.area}（中位户数 ${row.nhh} 户）</div>`,
              `<div style="display:flex;justify-content:space-between;gap:14px;"><span>静态固定阈值 (LOAO)</span><strong style="font-variant-numeric:tabular-nums;color:${row.static_cov < 90 ? th.red : th.ink};">${row.static_cov}%</strong></div>`,
              `<div style="display:flex;justify-content:space-between;gap:14px;margin-top:2px;"><span>户数自适配动态带</span><strong style="font-variant-numeric:tabular-nums;color:${th.green};">${row.dynamic_cov}%</strong></div>`
            ].join("");
          }
        }),
        grid: {
          top: 44,
          left: 48,
          right: 54,
          bottom: 32
        },
        xAxis: {
          type: "category",
          data: areas,
          axisLine: { lineStyle: { color: th.border } },
          axisTick: { show: false },
          axisLabel: {
            color: (val) => (val === "T007" ? th.accent : th.ink3),
            fontWeight: (val) => (val === "T007" ? 700 : 400),
            fontFamily: FONT_STD,
            fontSize: 10.5,
            interval: 0
          }
        },
        yAxis: {
          type: "value",
          min: 60,
          max: 100,
          interval: 10,
          splitLine: { lineStyle: { color: th.grid, type: "dashed" } },
          axisLabel: { color: th.ink3, fontFamily: FONT_STD, fontSize: 10.5, formatter: "{value}%" }
        },
        series: [
          {
            name: "静态固定阈值 (LOAO)",
            type: "bar",
            barGap: "18%",
            barMaxWidth: 12,
            data: curRows.map((r) => ({
              value: r.static_cov,
              itemStyle: {
                color: r.static_cov < 90 ? th.red : rgba(th.ink3, 0.55),
                borderRadius: [4, 4, 0, 0]
              }
            }))
          },
          {
            name: "户数自适配动态带",
            type: "bar",
            barMaxWidth: 12,
            itemStyle: {
              color: th.green,
              borderRadius: [4, 4, 0, 0]
            },
            data: curRows.map((r) => r.dynamic_cov),
            markLine: {
              silent: true,
              symbol: "none",
              lineStyle: { color: th.amber, width: 1.4, type: "dashed" },
              label: {
                formatter: "95%线",
                position: "end",
                distance: 6,
                color: th.amber,
                fontFamily: FONT_STD,
                fontSize: 10.5,
                fontWeight: 700
              },
              data: [{ yAxis: 95 }]
            }
          }
        ]
      };
    }

    function apply(notMerge = true) {
      if (chart.isDisposed()) return;
      chart.setOption(buildOption(), notMerge);
    }

    const rs = attachResize(host, chart);
    apply(true);

    return {
      update(nr) { curRows = nr || []; apply(true); },
      setTheme() { apply(true); },
      resize() { rs.resize(); },
      destroy() { rs.disconnect(); if (!chart.isDisposed()) chart.dispose(); }
    };
  }

  // =========================================================================
  // 6. 日界半窗示波器 (ECharts 5 · 精确半窗高亮 + 滚轮缩放 + 3x 导出)
  // =========================================================================
  function mountOscilloscope(el, simData) {
    const inst = initChartInstance(el);
    if (!inst) return renderFallbackNotice(el, "日界半窗示波器");
    const { host, chart } = inst;
    let cur = simData;

    function buildOption() {
      const th = getThemeColors();
      if (!cur || !cur.series) return {};
      const { t_ext, p_pos_ext, p_neg_ext, t_coarse, nodes_coarse } = cur.series;
      const hw = cur.half_window_h || 0.5;
      const posPts = t_ext.map((t, i) => [t, p_pos_ext[i]]);
      const negPts = t_ext.map((t, i) => [t, p_neg_ext[i]]);
      const coarsePts = t_coarse.map((t, i) => [t, nodes_coarse[i]]);
      const hasPV = p_neg_ext.some((v) => v > 0.01);

      const series = [
        {
          name: "15min 正向受电",
          type: "line",
          showSymbol: false,
          smooth: 0.12,
          data: posPts,
          lineStyle: { width: 2, color: th.accent },
          itemStyle: { color: th.accent },
          areaStyle: {
            color: new global.echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: rgba(th.accent, th.isDark ? 0.28 : 0.20) },
              { offset: 1, color: rgba(th.accent, 0.0) }
            ])
          },
          markArea: {
            silent: true,
            itemStyle: { color: rgba(th.amber, th.isDark ? 0.16 : 0.13) },
            label: { show: true, position: "insideTop", color: th.amber, fontFamily: FONT_STD, fontSize: 10.5, fontWeight: 600 },
            data: [
              [{ name: `00:00 日界 ±${hw}h`, xAxis: -hw }, { xAxis: hw }],
              [{ name: `24:00 日界 ±${hw}h`, xAxis: 24 - hw }, { xAxis: 24 + hw }]
            ]
          },
          markLine: {
            silent: true,
            symbol: "none",
            lineStyle: { color: th.amber, width: 1.4, type: "dashed" },
            label: { show: false },
            data: [{ xAxis: 0 }, { xAxis: 24 }]
          }
        },
        {
          name: `${cur.step_min}min 中心窗节点`,
          type: "line",
          symbol: "circle",
          symbolSize: 7,
          data: coarsePts,
          lineStyle: { width: 2.2, color: th.red },
          itemStyle: { color: th.surface, borderColor: th.red, borderWidth: 2 }
        }
      ];

      if (hasPV) {
        series.splice(1, 0, {
          name: "15min 光伏上网",
          type: "line",
          showSymbol: false,
          smooth: 0.15,
          data: negPts,
          lineStyle: { width: 1.8, color: th.green, type: "dashed" },
          itemStyle: { color: th.green }
        });
      }

      return {
        backgroundColor: "transparent",
        animation: !isReducedMotion(),
        toolbox: saveImageToolbox(th, `GridLoss_日界半窗示波器_${cur.step_min}min`),
        legend: {
          top: 8,
          left: 14,
          icon: "roundRect",
          itemWidth: 14,
          itemHeight: 4,
          itemGap: 16,
          textStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11.5 }
        },
        tooltip: Object.assign({}, baseTooltipStyle(th), {
          trigger: "axis",
          axisPointer: { type: "cross", lineStyle: { color: th.ink3, type: "dashed" } },
          formatter: (items) => {
            if (!items || !items.length) return "";
            const tVal = Number(items[0].value[0]).toFixed(2);
            const rows = items.map((it) => (
              `<div style="display:flex;justify-content:space-between;gap:14px;margin-top:3px;">` +
              `<span>${it.marker}${it.seriesName}</span>` +
              `<strong style="font-variant-numeric:tabular-nums;">${Number(it.value[1]).toFixed(3)} kW</strong></div>`
            )).join("");
            return `<div style="font-weight:700;margin-bottom:4px;">时刻 t = ${tVal} h</div>${rows}`;
          }
        }),
        dataZoom: [{ type: "inside", xAxisIndex: 0, filterMode: "none" }],
        grid: {
          top: 46,
          left: 56,
          right: 24,
          bottom: 34
        },
        xAxis: {
          type: "value",
          min: t_ext[0],
          max: t_ext[t_ext.length - 1],
          interval: 2,
          axisLine: { lineStyle: { color: th.border } },
          splitLine: { lineStyle: { color: th.grid, type: "dashed" } },
          axisLabel: {
            color: th.ink2,
            fontFamily: FONT_STD,
            fontSize: 11,
            formatter: (v) => (v >= 0 && v <= 24 && v % 4 === 0 ? `${v}:00` : "")
          }
        },
        yAxis: {
          type: "value",
          splitLine: { lineStyle: { color: th.grid, type: "dashed" } },
          axisLabel: {
            color: th.ink3,
            fontFamily: FONT_STD,
            fontSize: 11,
            formatter: (v) => `${Number(v).toFixed(1)} kW`
          }
        },
        series
      };
    }

    function apply(notMerge = true) {
      if (chart.isDisposed()) return;
      chart.setOption(buildOption(), notMerge);
    }

    const rs = attachResize(host, chart);
    apply(true);

    return {
      update(nd) { cur = nd; apply(true); },
      setTheme() { apply(true); },
      resize() { rs.resize(); },
      destroy() { rs.disconnect(); if (!chart.isDisposed()) chart.dispose(); }
    };
  }

  // =========================================================================
  // 7. 精度—通信流量帕累托前沿气泡图 (ECharts 5 · 对数舒展轴 + 零遮挡 + 可缩放)
  // =========================================================================
  function mountParetoFrontier(el, data) {
    const inst = initChartInstance(el);
    if (!inst) return renderFallbackNotice(el, "帕累托前沿气泡图");
    const { host, chart } = inst;
    let curData = data;
    let zoomLevel = 0; // 0: 全景(100%), 1: 125%, 2: 150%, 3: 180%
    const zoomRanges = [
      { pct: 100, xMin: 450, xMax: 12500, yMin: -0.5, yMax: 3.0 },
      { pct: 125, xMin: 480, xMax: 6800, yMin: -0.5, yMax: 3.0 },
      { pct: 150, xMin: 500, xMax: 4200, yMin: -0.5, yMax: 2.5 },
      { pct: 180, xMin: 500, xMax: 2600, yMin: -0.5, yMax: 1.5 }
    ];

    function buildOption() {
      const th = getThemeColors();
      const zr = zoomRanges[zoomLevel] || zoomRanges[0];
      const pts = (curData && curData.points) || [];
      const groups = [
        { name: "零误差前沿", rawGroup: "本平台零误差前沿", color: th.green },
        { name: "免改规约", rawGroup: "本平台零改规约", color: th.accent },
        { name: "传统基线", rawGroup: "传统基线", color: th.ink3 },
        { name: "无防护粗档", rawGroup: "无防护粗档", color: th.red }
      ];
      const pillBg = th.isDark ? "rgba(15,23,42,0.82)" : "rgba(255,255,255,0.86)";

      const series = groups.map((g) => {
        const items = pts.filter((p) => p.group === g.rawGroup).map((p) => {
          const isZero = p.p95_err === 0 && g.rawGroup.includes("零误差");
          const size = isZero ? 18 : (g.rawGroup.includes("本平台") ? 16 : 14);
          // 对数 X 轴下 8 个点天然舒展，再配精确错位标签，彻底杜绝任何碰字或压轴
          let pos = "top";
          let off = [0, -6];
          let shortName = p.name.replace(" (本平台)", "").replace(" (+6B 零误差)", "");
          if (shortName.includes("Mode B-240")) {
            pos = "top"; off = [16, -8]; shortName = "B-240\n620B · 0%";
          } else if (shortName.includes("Mode B-120")) {
            pos = "top"; off = [-14, -34]; shortName = "B-120\n1.19kB · 0%";
          } else if (shortName.includes("Mode C-120")) {
            pos = "top"; off = [8, -8]; shortName = "C-120/15\n1.93kB · 0%";
          } else if (shortName.includes("Mode A-120")) {
            pos = "top"; off = [0, -8]; shortName = "Mode A-120";
          } else if (shortName.includes("Mode A-60")) {
            pos = "right"; off = [8, 4]; shortName = "Mode A-60";
          } else if (shortName.includes("无补偿")) {
            pos = "right"; off = [8, 0]; shortName = "无补偿 60m";
          } else if (shortName.includes("原研究")) {
            pos = "left"; off = [-8, -14]; shortName = "原研究 E8";
          } else if (shortName.includes("15min")) {
            pos = "left"; off = [-8, -12]; shortName = "15m 全量";
          }
          return {
            name: p.name,
            value: [p.bytes, p.p95_err, p.saving_pct],
            raw: p,
            symbolSize: size,
            label: {
              show: true,
              position: pos,
              offset: off,
              distance: 5,
              formatter: () => shortName,
              color: isZero ? g.color : th.ink2,
              backgroundColor: pillBg,
              borderRadius: 4,
              padding: [2, 4],
              lineHeight: 13,
              fontWeight: isZero ? 700 : 600,
              fontFamily: FONT_STD,
              fontSize: 10
            }
          };
        });
        const baseObj = {
          name: g.name,
          type: "scatter",
          data: items,
          itemStyle: {
            color: new global.echarts.graphic.RadialGradient(0.35, 0.3, 0.85, [
              { offset: 0, color: "#FFFFFF" },
              { offset: 0.28, color: g.color },
              { offset: 1, color: rgba(g.color, 0.92) }
            ]),
            borderColor: th.surface,
            borderWidth: 2,
            shadowBlur: 12,
            shadowColor: rgba(g.color, 0.40)
          },
          emphasis: { scale: 1.28 }
        };
        if (g.rawGroup === "无防护粗档") {
          baseObj.markLine = {
            silent: true,
            symbol: "none",
            lineStyle: { color: th.red, width: 1.4, type: "dashed" },
            label: {
              formatter: "δ = 2.0% 红线",
              position: "insideEndTop",
              color: th.red,
              backgroundColor: pillBg,
              borderRadius: 4,
              padding: [2, 6],
              fontFamily: FONT_STD,
              fontSize: 10.5,
              fontWeight: 600
            },
            data: [{ yAxis: 2.0 }]
          };
        }
        if (g.rawGroup === "本平台零误差前沿") {
          baseObj.markArea = {
            silent: true,
            itemStyle: {
              color: new global.echarts.graphic.LinearGradient(0, 0, 1, 0, [
                { offset: 0, color: rgba(th.green, th.isDark ? 0.18 : 0.12) },
                { offset: 1, color: rgba(th.green, 0.02) }
              ]),
              borderColor: rgba(th.green, 0.28),
              borderWidth: 1,
              borderType: "dashed"
            },
            label: {
              show: true,
              position: "insideTopLeft",
              distance: 6,
              color: th.green,
              fontFamily: FONT_STD,
              fontSize: 10,
              fontWeight: 700
            },
            data: [[{ name: "零误差省流最优区", xAxis: 490, yAxis: -0.22 }, { xAxis: 2550, yAxis: 1.42 }]]
          };
        }
        return baseObj;
      });

      // 叠加平滑帕累托最优包络连线（串联 B-240 -> B-120 -> C-120/15）
      const frontierPts = pts
        .filter((p) => p.group === "本平台零误差前沿")
        .sort((a, b) => a.bytes - b.bytes)
        .map((p) => [p.bytes, p.p95_err]);
      if (frontierPts.length >= 2) {
        series.unshift({
          name: "_frontier_line",
          type: "line",
          silent: true,
          symbol: "none",
          data: frontierPts,
          lineStyle: { color: rgba(th.green, 0.65), width: 2.4, type: "solid" }
        });
      }

      return {
        backgroundColor: "transparent",
        animation: !isReducedMotion(),
        toolbox: saveImageToolbox(th, "GridLoss_精度与通信字节帕累托前沿", { zoom: true }),
        legend: {
          top: 8,
          left: 12,
          right: 92,
          icon: "circle",
          itemWidth: 8,
          itemHeight: 8,
          itemGap: 12,
          data: groups.map((g) => g.name),
          textStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11 }
        },
        tooltip: Object.assign({}, baseTooltipStyle(th), {
          formatter: (params) => {
            const p = params.data && params.data.raw;
            if (!p) return "";
            return [
              `<div style="font-weight:700;margin-bottom:5px;">${escHtml(p.name)}</div>`,
              `<div style="display:flex;justify-content:space-between;gap:16px;"><span>DL/T 698 单户日流量</span><strong style="font-variant-numeric:tabular-nums;">${escHtml(p.bytes)} B/日</strong></div>`,
              `<div style="display:flex;justify-content:space-between;gap:16px;margin-top:2px;"><span>在线求积 P95 误差</span><strong style="color:${p.p95_err === 0 ? th.green : (p.p95_err > 2 ? th.red : th.accent)};font-variant-numeric:tabular-nums;">${Number(p.p95_err).toFixed(3)}%</strong></div>`,
              `<div style="display:flex;justify-content:space-between;gap:16px;margin-top:2px;"><span>相对 15min 字节净省</span><strong style="font-variant-numeric:tabular-nums;">${Number(p.saving_pct).toFixed(2)}%</strong></div>`
            ].join("");
          }
        }),
        grid: { top: 68, left: 56, right: 26, bottom: 48 },
        xAxis: {
          type: "log",
          logBase: 10,
          name: "单户日通信流量 (DL/T 698.45 对数标尺 · 越左越省流)",
          nameLocation: "middle",
          nameGap: 28,
          min: zr.xMin,
          max: zr.xMax,
          nameTextStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 10.5 },
          axisLine: { lineStyle: { color: th.border } },
          splitLine: { lineStyle: { color: th.grid, type: "dashed" } },
          axisLabel: {
            color: th.ink3,
            fontFamily: FONT_STD,
            fontSize: 10.5,
            formatter: (v) => {
              if (v === 500 || v === 1000 || v === 2000 || v === 5000 || v === 10000) {
                return v >= 1000 ? `${v / 1000}k B` : `${v} B`;
              }
              return "";
            }
          }
        },
        yAxis: {
          type: "value",
          name: "P95 误差 (%)",
          nameGap: 14,
          min: zr.yMin,
          max: zr.yMax,
          interval: 0.5,
          nameTextStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 10.5 },
          splitLine: { lineStyle: { color: th.grid, type: "dashed" } },
          axisLabel: {
            color: th.ink3,
            fontFamily: FONT_STD,
            fontSize: 10.5,
            formatter: (v) => (v < 0 || v > 3.01 ? "" : `${Number(v).toFixed(1)}%`)
          }
        },
        series
      };
    }

    function apply(notMerge = true) {
      if (chart.isDisposed()) return;
      chart.setOption(buildOption(), notMerge);
    }

    const rs = attachResize(host, chart);
    apply(true);

    return {
      update(nd) { curData = nd; apply(true); },
      setTheme() { apply(true); },
      zoom(dir) {
        if (dir === 0) zoomLevel = 0;
        else zoomLevel = Math.max(0, Math.min(zoomRanges.length - 1, zoomLevel + dir));
        apply(true);
        return zoomRanges[zoomLevel].pct;
      },
      getZoomPct() { return zoomRanges[zoomLevel].pct; },
      resetView() { zoomLevel = 0; apply(true); return 100; },
      resize() { rs.resize(); },
      destroy() { rs.disconnect(); if (!chart.isDisposed()) chart.dispose(); }
    };
  }

  // =========================================================================
  // 8. 五维工程综合效能雷达图 (ECharts 5 · 饱满居中 + 支持实时缩放)
  // =========================================================================
  function mountRadarModes(el, data) {
    const inst = initChartInstance(el);
    if (!inst) return renderFallbackNotice(el, "五维效能雷达图");
    const { host, chart } = inst;
    let curData = data;
    let scalePct = 100; // 75% ~ 125%，对应实际半径 48% ~ 78%

    function calcRadius() {
      const r = Math.round(64 * (scalePct / 100));
      return `${Math.max(46, Math.min(78, r))}%`;
    }

    function shortRadarName(name) {
      if (!name) return "";
      if (name.includes("E8")) return "原 E8";
      if (name.includes("A-60")) return "Mode A-60";
      if (name.includes("C-120")) return "Mode C-120/15";
      if (name.includes("B-120")) return "Mode B-120";
      return name;
    }

    function buildOption() {
      const th = getThemeColors();
      const inds = (curData && curData.indicators) || [];
      const ser = (curData && curData.series) || [];
      const colors = [
        th.red,
        th.accent,
        th.green,
        th.amber
      ];

      return {
        backgroundColor: "transparent",
        animation: !isReducedMotion(),
        toolbox: saveImageToolbox(th, "GridLoss_五维工程综合效能雷达图"),
        color: colors,
        legend: {
          bottom: 8,
          left: "center",
          icon: "roundRect",
          itemWidth: 12,
          itemHeight: 4,
          itemGap: 14,
          textStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11 },
          formatter: shortRadarName
        },
        tooltip: Object.assign({}, baseTooltipStyle(th), { trigger: "item" }),
        radar: {
          shape: "circle",
          center: ["50%", "47%"],
          radius: calcRadius(),
          splitNumber: 4,
          indicator: inds,
          axisName: {
            color: th.ink,
            fontFamily: FONT_STD,
            fontSize: 11.5,
            fontWeight: 600
          },
          axisNameGap: 10,
          splitLine: { lineStyle: { color: th.grid, type: "dashed" } },
          axisLine: { lineStyle: { color: th.border } },
          splitArea: {
            areaStyle: {
              color: th.isDark
                ? ["rgba(56,189,248,0.03)", "rgba(56,189,248,0.065)"]
                : ["rgba(0,113,227,0.018)", "rgba(0,113,227,0.045)"]
            }
          }
        },
        series: [
          {
            type: "radar",
            symbol: "circle",
            symbolSize: 6.5,
            data: ser.map((s, idx) => ({
              name: s.name,
              value: s.values,
              lineStyle: {
                width: idx === 0 ? 1.8 : 2.6,
                type: idx === 0 ? "dashed" : "solid",
                color: colors[idx % colors.length],
                shadowBlur: idx === 0 ? 0 : 8,
                shadowColor: rgba(colors[idx % colors.length], 0.35)
              },
              itemStyle: {
                color: colors[idx % colors.length],
                borderColor: th.surface,
                borderWidth: 1.5
              },
              areaStyle: { color: rgba(colors[idx % colors.length], idx === 0 ? 0.08 : 0.16) }
            }))
          }
        ]
      };
    }

    function apply(notMerge = true) {
      if (chart.isDisposed()) return;
      chart.setOption(buildOption(), notMerge);
    }

    const onWheel = (e) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      const dir = e.deltaY < 0 ? 1 : -1;
      scalePct = Math.max(75, Math.min(125, scalePct + dir * 10));
      chart.setOption({ radar: { radius: calcRadius() } });
      const lbl = document.getElementById("zoomVal-radar");
      if (lbl) lbl.textContent = `${scalePct}%`;
    };
    host.addEventListener("wheel", onWheel, { passive: false });

    const rs = attachResize(host, chart);
    apply(true);

    return {
      update(nd) { curData = nd; apply(true); },
      setTheme() { apply(true); },
      zoom(dir) {
        if (dir === 0) scalePct = 100;
        else scalePct = Math.max(75, Math.min(125, scalePct + dir * 10));
        chart.setOption({ radar: { radius: calcRadius() } });
        return scalePct;
      },
      getZoomPct() { return scalePct; },
      resetView() {
        scalePct = 100;
        chart.setOption({ radar: { radius: calcRadius() } });
        return 100;
      },
      resize() { rs.resize(); },
      destroy() {
        host.removeEventListener("wheel", onWheel);
        rs.disconnect();
        if (!chart.isDisposed()) chart.dispose();
      }
    };
  }

  // =========================================================================
  // 9. 防假高损 & 防误报二级分流治理成效双联图 (ECharts 5 · 零重叠精排)
  // =========================================================================
  function mountGovernanceImpact(el, data) {
    const inst = initChartInstance(el);
    if (!inst) return renderFallbackNotice(el, "防误报治理成效图");
    const { host, chart } = inst;
    let curData = data;

    function buildOption() {
      const th = getThemeColors();
      const sym = (curData && curData.symmetry) || { labels: [], dlam_p95_pp: [], r95_pct: [] };
      const tri = (curData && curData.triage) || { single_day_fpr: 99.9, triage_fpr: 0.1, single_day_tpr: 100, triage_tpr: 100 };

      return {
        backgroundColor: "transparent",
        animation: !isReducedMotion(),
        toolbox: saveImageToolbox(th, "GridLoss_防假高损与防误报治理成效"),
        legend: {
          top: 6,
          right: 48,
          icon: "roundRect",
          itemWidth: 11,
          itemHeight: 8,
          itemGap: 14,
          data: ["传统单日告警", "本平台二级分流"],
          textStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11 }
        },
        title: [
          {
            text: "四维对称防火墙 · 假线损 P95 (pp)",
            left: "25%",
            top: 32,
            textAlign: "center",
            textStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11.5, fontWeight: 600 }
          },
          {
            text: "二级分流 · 1,000 组真/假异常 (%)",
            left: "76%",
            top: 32,
            textAlign: "center",
            textStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11.5, fontWeight: 600 }
          }
        ],
        tooltip: Object.assign({}, baseTooltipStyle(th), {
          trigger: "axis",
          axisPointer: { type: "shadow" }
        }),
        grid: [
          { left: 48, right: "55%", top: 76, bottom: 52 },
          { left: "58%", right: 20, top: 76, bottom: 52 }
        ],
        xAxis: [
          {
            gridIndex: 0,
            type: "category",
            data: ["非对称失配\n(左矩/梯形)", "对称梯形\n(契约拦截)", "Mode B\n(+6B 配平)"],
            axisLine: { lineStyle: { color: th.border } },
            axisTick: { show: false },
            axisLabel: { color: th.ink2, fontFamily: FONT_STD, fontSize: 10.5, interval: 0, lineHeight: 14, margin: 10 }
          },
          {
            gridIndex: 1,
            type: "category",
            data: ["假异常误报率\n(越低越好)", "真窃电检出率\n(越高越好)"],
            axisLine: { lineStyle: { color: th.border } },
            axisTick: { show: false },
            axisLabel: { color: th.ink2, fontFamily: FONT_STD, fontSize: 10.5, interval: 0, lineHeight: 14, margin: 10 }
          }
        ],
        yAxis: [
          {
            gridIndex: 0,
            type: "value",
            max: 1.4,
            interval: 0.35,
            splitLine: { lineStyle: { color: th.grid, type: "dashed" } },
            axisLabel: { color: th.ink3, fontFamily: FONT_STD, fontSize: 10, formatter: (v) => `${v.toFixed(2)}` }
          },
          {
            gridIndex: 1,
            type: "value",
            max: 120,
            interval: 25,
            splitLine: { lineStyle: { color: th.grid, type: "dashed" } },
            axisLabel: { color: th.ink3, fontFamily: FONT_STD, fontSize: 10, formatter: (v) => (v > 100 ? "" : `${v}%`) }
          }
        ],
        series: [
          {
            name: "线损偏差 P95 (pp)",
            type: "bar",
            xAxisIndex: 0,
            yAxisIndex: 0,
            barMaxWidth: 34,
            data: sym.dlam_p95_pp.map((v, i) => {
              const c = i === 0 ? th.red : (i === 1 ? th.accent : th.green);
              return {
                value: v,
                itemStyle: {
                  color: new global.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                    { offset: 0, color: c },
                    { offset: 1, color: rgba(c, 0.58) }
                  ]),
                  borderRadius: [8, 8, 2, 2],
                  shadowBlur: 10,
                  shadowOffsetY: 4,
                  shadowColor: rgba(c, 0.28)
                }
              };
            }),
            label: {
              show: true,
              position: "top",
              distance: 6,
              color: th.ink,
              fontFamily: FONT_STD,
              fontSize: 11,
              fontWeight: 700,
              formatter: (p) => (p.value === 0 ? "0.0000" : `${Number(p.value).toFixed(4)}`)
            }
          },
          {
            name: "传统单日告警",
            type: "bar",
            xAxisIndex: 1,
            yAxisIndex: 1,
            barMaxWidth: 26,
            barGap: "36%",
            itemStyle: {
              color: new global.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: th.red },
                { offset: 1, color: rgba(th.red, 0.55) }
              ]),
              borderRadius: [8, 8, 2, 2],
              shadowBlur: 8,
              shadowOffsetY: 3,
              shadowColor: rgba(th.red, 0.25)
            },
            data: [tri.single_day_fpr, tri.single_day_tpr],
            label: {
              show: true,
              position: "top",
              distance: 6,
              color: th.red,
              fontFamily: FONT_STD,
              fontSize: 11,
              fontWeight: 700,
              formatter: "{c}%"
            }
          },
          {
            name: "本平台二级分流",
            type: "bar",
            xAxisIndex: 1,
            yAxisIndex: 1,
            barMaxWidth: 26,
            itemStyle: {
              color: new global.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: th.green },
                { offset: 1, color: rgba(th.green, 0.60) }
              ]),
              borderRadius: [8, 8, 2, 2],
              shadowBlur: 10,
              shadowOffsetY: 3,
              shadowColor: rgba(th.green, 0.28)
            },
            data: [tri.triage_fpr, tri.triage_tpr],
            label: {
              show: true,
              position: "top",
              distance: 6,
              color: th.green,
              fontFamily: FONT_STD,
              fontSize: 11,
              fontWeight: 700,
              formatter: "{c}%"
            }
          }
        ]
      };
    }

    function apply(notMerge = true) {
      if (chart.isDisposed()) return;
      chart.setOption(buildOption(), notMerge);
    }

    const rs = attachResize(host, chart);
    apply(true);

    return {
      update(nd) { curData = nd; apply(true); },
      setTheme() { apply(true); },
      resize() { rs.resize(); },
      destroy() { rs.disconnect(); if (!chart.isDisposed()) chart.dispose(); }
    };
  }

  // =========================================================================
  // 10. 回采触发率三级压降与台区 Top-K 协同效能双轴图 (ECharts 5 · 零重叠精排)
  // =========================================================================
  function mountTopKCollab(el, data) {
    const inst = initChartInstance(el);
    if (!inst) return renderFallbackNotice(el, "Top-K 协同效能图");
    const { host, chart } = inst;
    let curData = data;

    function compactStageName(name) {
      if (!name) return "";
      if (name.includes("E8")) return "原研究 E8\n(盲触发)";
      if (name.includes("A-60")) return "Mode A-60\n(式10b闭环)";
      if (name.includes("0.2%")) return "Top-K 协同\n(δ=0.2%)";
      if (name.includes("0.5%")) return "Top-K 协同\n(δ=0.5%)";
      return name;
    }

    function buildOption() {
      const th = getThemeColors();
      const stages = (curData && curData.stages) || [];
      const names = stages.map((s) => compactStageName(s.name));
      const backfills = stages.map((s) => s.backfill_pct);
      const savings = stages.map((s) => s.saving_pct);

      return {
        backgroundColor: "transparent",
        animation: !isReducedMotion(),
        toolbox: saveImageToolbox(th, "GridLoss_TopK边端协同回采压降"),
        legend: {
          top: 8,
          left: 14,
          right: 48,
          icon: "roundRect",
          itemWidth: 12,
          itemHeight: 8,
          itemGap: 14,
          textStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 11 }
        },
        tooltip: Object.assign({}, baseTooltipStyle(th), {
          trigger: "axis",
          axisPointer: { type: "shadow" },
          formatter: (items) => {
            if (!items || !items.length) return "";
            const st = stages[items[0].dataIndex];
            return [
              `<div style="font-weight:700;margin-bottom:5px;">${st.name.replace("\n", " ")}</div>`,
              `<div style="display:flex;justify-content:space-between;gap:14px;"><span>户-日回采触发率</span><strong style="color:${st.backfill_pct > 20 ? th.red : th.amber};font-variant-numeric:tabular-nums;">${st.backfill_pct}%</strong></div>`,
              `<div style="display:flex;justify-content:space-between;gap:14px;margin-top:2px;"><span>全网通信净省点数</span><strong style="color:${th.green};font-variant-numeric:tabular-nums;">${st.saving_pct}%</strong></div>`,
              `<div style="margin-top:4px;font-size:11px;color:${th.ink3};">精度约束：${st.max_err_note}</div>`
            ].join("");
          }
        }),
        grid: { top: 76, left: 52, right: 52, bottom: 50 },
        xAxis: {
          type: "category",
          data: names,
          axisLine: { lineStyle: { color: th.border } },
          axisTick: { show: false },
          axisLabel: { color: th.ink2, fontFamily: FONT_STD, fontSize: 10.5, interval: 0, lineHeight: 14, margin: 10 }
        },
        yAxis: [
          {
            type: "value",
            name: "回采率 (%)",
            nameGap: 14,
            min: 0,
            max: 100,
            interval: 25,
            nameTextStyle: { color: th.ink2, fontFamily: FONT_STD, fontSize: 10.5 },
            splitLine: { lineStyle: { color: th.grid, type: "dashed" } },
            axisLabel: { color: th.ink3, fontFamily: FONT_STD, fontSize: 10.5, formatter: "{value}%" }
          },
          {
            type: "value",
            name: "净省率 (%)",
            nameGap: 14,
            min: 0,
            max: 100,
            interval: 25,
            nameTextStyle: { color: th.green, fontFamily: FONT_STD, fontSize: 10.5 },
            splitLine: { show: false },
            axisLabel: { color: th.green, fontFamily: FONT_STD, fontSize: 10.5, formatter: "{value}%" }
          }
        ],
        series: [
          {
            name: "户-日触发回采率（越低越优）",
            type: "bar",
            yAxisIndex: 0,
            barMaxWidth: 38,
            data: backfills.map((v, i) => {
              const c = i === 0 ? th.red : (i === 1 ? th.amber : th.accent);
              return {
                value: v,
                itemStyle: {
                  color: new global.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                    { offset: 0, color: c },
                    { offset: 1, color: rgba(c, 0.56) }
                  ]),
                  borderRadius: [8, 8, 2, 2],
                  shadowBlur: 10,
                  shadowOffsetY: 4,
                  shadowColor: rgba(c, 0.28)
                }
              };
            }),
            label: {
              show: true,
              position: "top",
              distance: 6,
              color: th.ink,
              fontFamily: FONT_STD,
              fontSize: 11,
              fontWeight: 700,
              formatter: "{c}%"
            }
          },
          {
            name: "全网净省点数率（越高越优）",
            type: "line",
            yAxisIndex: 1,
            smooth: 0.28,
            symbol: "circle",
            symbolSize: 9,
            data: savings.map((v, i) => ({
              value: v,
              label: {
                position: i === 0 ? "right" : "top",
                offset: i === 0 ? [18, -14] : [0, -4]
              }
            })),
            lineStyle: {
              width: 3,
              color: th.green,
              shadowBlur: 8,
              shadowColor: rgba(th.green, 0.35)
            },
            areaStyle: {
              color: new global.echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: rgba(th.green, th.isDark ? 0.24 : 0.16) },
                { offset: 1, color: rgba(th.green, 0.0) }
              ])
            },
            itemStyle: { color: th.green, borderColor: th.surface, borderWidth: 2.2 },
            label: {
              show: true,
              distance: 6,
              color: th.green,
              backgroundColor: th.isDark ? "rgba(15,23,42,0.92)" : "rgba(255,255,255,0.96)",
              borderColor: rgba(th.green, 0.45),
              borderWidth: 1,
              borderRadius: 6,
              padding: [3, 7],
              fontFamily: FONT_STD,
              fontSize: 10.5,
              fontWeight: 700,
              formatter: "净省 {c}%"
            }
          }
        ]
      };
    }

    function apply(notMerge = true) {
      if (chart.isDisposed()) return;
      chart.setOption(buildOption(), notMerge);
    }

    const rs = attachResize(host, chart);
    apply(true);

    return {
      update(nd) { curData = nd; apply(true); },
      setTheme() { apply(true); },
      resize() { rs.resize(); },
      destroy() { rs.disconnect(); if (!chart.isDisposed()) chart.dispose(); }
    };
  }

  global.GridCharts = {
    getThemeColors,
    mountBar3D,
    mountPie3D,
    mountSurface3D,
    mountMultiLine,
    mountAreaCoverage,
    mountOscilloscope,
    mountParetoFrontier,
    mountRadarModes,
    mountGovernanceImpact,
    mountTopKCollab
  };
})(window);
