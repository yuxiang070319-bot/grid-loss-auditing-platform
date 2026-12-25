/* ============================================================================
 * GridCharts — 原生零依赖高 DPI 硬件加速 3D/2D 立体图表引擎 (frontend_src/engine3d.js)
 * 特性：
 *   - 零 CDN 依赖，双击本地 HTML 与在线模式 100% 一致流畅运行
 *   - Apple Design 物理惯性拖拽（pointerdown + setPointerCapture + 指数阻尼滑行 + 随时可打断）
 *   - 实时感知 5 款 CSS 主题变量（切换主题即刻同步重绘所有 3D 光照与文字对比度）
 *   - 6 大核心组件：Bar3D / Pie3D / Surface3D / MultiLine / AreaCoverage / Oscilloscope
 * ============================================================================ */
(function (global) {
  "use strict";

  const FONT_STD = '"Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans SC", "Segoe UI", Arial, sans-serif';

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

  function shadeColor(hex, factor) {
    const [r, g, b] = hexToRgb(hex);
    const clamp = (x) => Math.max(0, Math.min(255, Math.round(x)));
    if (factor >= 0) {
      return `rgb(${clamp(r + (255 - r) * factor)}, ${clamp(g + (255 - g) * factor)}, ${clamp(b + (255 - b) * factor)})`;
    }
    const f = 1 + factor;
    return `rgb(${clamp(r * f)}, ${clamp(g * f)}, ${clamp(b * f)})`;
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
      surface: cssVar("--surface", isDark ? "#171C28" : "#FFFFFF"),
      ink: cssVar("--ink", isDark ? "#F5F5F7" : "#1D1D1F"),
      ink2: cssVar("--ink-2", isDark ? "#A1A1A6" : "#515154"),
      ink3: cssVar("--ink-3", isDark ? "#6E6E73" : "#86868B"),
      accent: cssVar("--accent", isDark ? "#2997FF" : "#0071E3"),
      green: cssVar("--green", isDark ? "#30D158" : "#10B981"),
      amber: cssVar("--amber", isDark ? "#FF9F0A" : "#D97706"),
      red: cssVar("--red", isDark ? "#FF453A" : "#E11D48"),
      teal: cssVar("--teal", isDark ? "#38BDF8" : "#0EA5E9"),
      purple: cssVar("--purple", isDark ? "#A78BFA" : "#6366F1"),
      grid: cssVar("--chart-grid", isDark ? "rgba(255,255,255,0.09)" : "rgba(15,23,42,0.08)")
    };
  }

  function isReducedMotion() {
    return document.documentElement.getAttribute("data-motion") === "reduced" ||
      (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function setupCanvas(canvas) {
    const rect = canvas.parentElement ? canvas.parentElement.getBoundingClientRect() : canvas.getBoundingClientRect();
    const w = Math.max(260, Math.floor(rect.width || 520));
    const h = Math.max(220, Math.floor(rect.height || 340));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
      canvas.style.width = w + "px";
      canvas.style.height = h + "px";
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w, h };
  }

  function project3D(x, y, z, yaw, pitch, scale, cx, cy) {
    const cyaw = Math.cos(yaw), syaw = Math.sin(yaw);
    const cp = Math.cos(pitch), sp = Math.sin(pitch);
    const x1 = x * cyaw - y * syaw;
    const y1 = x * syaw + y * cyaw;      // y1 越大表示越靠近屏幕前景
    const y2 = y1 * sp - z * cp;
    const camDepth = -y1 * cp - z * sp;  // 相机距离：越大越远，越小越近
    const persp = 1 / (1 + camDepth * 0.06);
    return {
      sx: cx + x1 * scale * persp,
      sy: cy + y2 * scale * persp,
      depth: camDepth,
      y1
    };
  }

  function heatColor(t) {
    // 0 -> emerald, 0.35 -> sky blue, 0.68 -> amber, 1.0 -> crimson
    const stops = [
      [0.0, [16, 185, 129]],
      [0.33, [14, 165, 233]],
      [0.66, [245, 158, 11]],
      [1.0, [244, 63, 94]]
    ];
    const v = Math.max(0, Math.min(1, t));
    for (let i = 0; i < stops.length - 1; i++) {
      const [t0, c0] = stops[i], [t1, c1] = stops[i + 1];
      if (v <= t1) {
        const u = (v - t0) / Math.max(t1 - t0, 1e-6);
        const r = Math.round(c0[0] + (c1[0] - c0[0]) * u);
        const g = Math.round(c0[1] + (c1[1] - c0[1]) * u);
        const b = Math.round(c0[2] + (c1[2] - c0[2]) * u);
        return `rgb(${r},${g},${b})`;
      }
    }
    return "rgb(244,63,94)";
  }

  function pointInPoly(px, py, pts) {
    let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const xi = pts[i].sx, yi = pts[i].sy, xj = pts[j].sx, yj = pts[j].sy;
      const hit = ((yi > py) !== (yj > py)) && (px < (xj - xi) * (py - yi) / ((yj - yi) || 1e-9) + xi);
      if (hit) inside = !inside;
    }
    return inside;
  }

  function attachOrbitHandlers(canvas, state, onChange) {
    let dragging = false, lastX = 0, lastY = 0;
    const onDown = (e) => {
      dragging = true;
      state.vx = 0; state.vy = 0;
      lastX = e.clientX; lastY = e.clientY;
      canvas.setPointerCapture && canvas.setPointerCapture(e.pointerId);
      canvas.style.cursor = "grabbing";
    };
    const onMove = (e) => {
      const rect = canvas.getBoundingClientRect();
      state.mx = e.clientX - rect.left;
      state.my = e.clientY - rect.top;
      state.clientX = e.clientX;
      state.clientY = e.clientY;
      if (dragging) {
        const dx = e.clientX - lastX;
        const dy = e.clientY - lastY;
        lastX = e.clientX; lastY = e.clientY;
        state.yaw += dx * 0.0085;
        state.pitch = Math.max(0.22, Math.min(1.18, state.pitch + dy * 0.0065));
        state.vx = dx * 0.0085;
        state.vy = dy * 0.0065;
        onChange();
      } else {
        onChange();
      }
    };
    const onUp = (e) => {
      if (!dragging) return;
      dragging = false;
      canvas.releasePointerCapture && canvas.releasePointerCapture(e.pointerId);
      canvas.style.cursor = "grab";
    };
    const onLeave = () => {
      state.mx = -9999; state.my = -9999;
      onChange();
    };
    canvas.style.cursor = "grab";
    canvas.addEventListener("pointerdown", onDown);
    canvas.addEventListener("pointermove", onMove);
    canvas.addEventListener("pointerup", onUp);
    canvas.addEventListener("pointercancel", onUp);
    canvas.addEventListener("pointerleave", onLeave);
    return () => {
      canvas.removeEventListener("pointerdown", onDown);
      canvas.removeEventListener("pointermove", onMove);
      canvas.removeEventListener("pointerup", onUp);
      canvas.removeEventListener("pointercancel", onUp);
      canvas.removeEventListener("pointerleave", onLeave);
    };
  }

  // =========================================================================
  // 1. 3D 立体柱状图 (Bar3D)
  // =========================================================================
  function mountBar3D(canvas, data, opts = {}) {
    const defYaw = -0.62, defPitch = 0.50;
    const st = { yaw: defYaw, pitch: defPitch, vx: 0, vy: 0, mx: -9999, my: -9999, clientX: 0, clientY: 0, prog: isReducedMotion() ? 1 : 0, autoSpin: false, dead: false };
    let curData = data;
    let rafId = null;

    function draw() {
      if (st.dead) return;
      const { ctx, w, h } = setupCanvas(canvas);
      const th = getThemeColors();
      ctx.clearRect(0, 0, w, h);

      const xCats = curData.x_categories || [];
      const yCats = curData.y_categories || [];
      const mat = curData.matrix || [];
      const nx = xCats.length, ny = yCats.length;
      const palette = [th.accent, th.green, th.amber];

      const scale = Math.min(w, h) * (w < 460 ? 0.112 : 0.130);
      const cx = w * 0.50;
      const cy = h * 0.64;
      const P = (x, y, z) => project3D(x, y, z, st.yaw, st.pitch, scale, cx, cy);

      const xSpan = (nx - 1) * 0.55;
      const ySpan = (ny - 1) * 0.62;
      const zMax = 2.45;

      // 3D Floor Plate
      const f0 = P(-xSpan - 0.65, -ySpan - 0.65, 0);
      const f1 = P(xSpan + 0.65, -ySpan - 0.65, 0);
      const f2 = P(xSpan + 0.65, ySpan + 0.65, 0);
      const f3 = P(-xSpan - 0.65, ySpan + 0.65, 0);
      ctx.beginPath();
      ctx.moveTo(f0.sx, f0.sy); ctx.lineTo(f1.sx, f1.sy); ctx.lineTo(f2.sx, f2.sy); ctx.lineTo(f3.sx, f3.sy);
      ctx.closePath();
      ctx.fillStyle = th.isDark ? "rgba(255,255,255,0.035)" : "rgba(15,23,42,0.03)";
      ctx.fill();
      ctx.strokeStyle = th.grid;
      ctx.lineWidth = 1;
      ctx.stroke();

      // Floor grid + Z reference ticks (0, 25, 50, 75, 100%)
      for (let t = 0; t <= 4; t++) {
        const z = (t / 4) * zMax;
        const a = P(-xSpan - 0.65, -ySpan - 0.65, z);
        const b = P(xSpan + 0.65, -ySpan - 0.65, z);
        const c = P(-xSpan - 0.65, ySpan + 0.65, z);
        ctx.beginPath();
        ctx.moveTo(a.sx, a.sy); ctx.lineTo(b.sx, b.sy);
        ctx.moveTo(a.sx, a.sy); ctx.lineTo(c.sx, c.sy);
        ctx.strokeStyle = th.grid;
        ctx.lineWidth = 0.85;
        ctx.stroke();

        ctx.fillStyle = th.ink3;
        ctx.font = `10.5px ${FONT_STD}`;
        ctx.textAlign = "right";
        ctx.fillText(`${t * 25}%`, a.sx - 6, a.sy + 3);
      }

      // Build bars & sort strictly back-to-front by base-plane camera depth (farthest first)
      const easeProg = 1 - Math.pow(1 - st.prog, 3);
      const bw = 0.34, bd = 0.34;
      const bars = mat.map(([xi, yi, val]) => {
        const gx = (xi - (nx - 1) / 2) * 1.10;
        const gy = (yi - (ny - 1) / 2) * 1.24;
        const gz = Math.max(0.06, (val / 100) * zMax * easeProg);
        const baseC = P(gx, gy, 0);
        return { xi, yi, val, gx, gy, gz, depth: baseC.depth, color: palette[yi % palette.length] };
      });
      bars.sort((a, b) => b.depth - a.depth);

      let hovered = null;
      for (const bar of bars) {
        const { gx, gy, gz, color } = bar;
        const hx = bw / 2, hy = bd / 2;
        const b0 = P(gx - hx, gy - hy, 0), b1 = P(gx + hx, gy - hy, 0), b2 = P(gx + hx, gy + hy, 0), b3 = P(gx - hx, gy + hy, 0);
        const t0 = P(gx - hx, gy - hy, gz), t1 = P(gx + hx, gy - hy, gz), t2 = P(gx + hx, gy + hy, gz), t3 = P(gx - hx, gy + hy, gz);

        const sideFaces = [
          { pts: [b0, b1, t1, t0], shade: -0.22, kind: "side" },
          { pts: [b1, b2, t2, t1], shade: -0.34, kind: "side" },
          { pts: [b2, b3, t3, t2], shade: -0.14, kind: "side" },
          { pts: [b3, b0, t0, t3], shade: -0.28, kind: "side" }
        ];
        sideFaces.forEach((fc) => {
          fc.depth = fc.pts.reduce((a, p) => a + p.depth, 0) / 4;
        });
        sideFaces.sort((a, b) => b.depth - a.depth);
        const faces = sideFaces.concat([{ pts: [t0, t1, t2, t3], shade: 0.18, kind: "top", depth: -999 }]);

        const isHit = faces.some((fc) => pointInPoly(st.mx, st.my, fc.pts));
        if (isHit) hovered = bar;

        for (const fc of faces) {
          ctx.beginPath();
          fc.pts.forEach((pt, idx) => (idx === 0 ? ctx.moveTo(pt.sx, pt.sy) : ctx.lineTo(pt.sx, pt.sy)));
          ctx.closePath();
          const boost = isHit ? 0.18 : 0;
          ctx.fillStyle = shadeColor(color, fc.shade + boost);
          ctx.fill();
          ctx.strokeStyle = fc.kind === "top"
            ? (th.isDark ? "rgba(255,255,255,0.34)" : "rgba(255,255,255,0.65)")
            : (th.isDark ? "rgba(0,0,0,0.28)" : "rgba(15,23,42,0.12)");
          ctx.lineWidth = fc.kind === "top" ? 1 : 0.7;
          ctx.stroke();
        }

        // Top value label on high bars or hovered bar
        if (bar.xi === 4 || bar.xi === 1 || isHit) {
          const topC = P(gx, gy, gz + 0.14);
          ctx.fillStyle = isHit ? th.ink : th.ink2;
          ctx.font = `${isHit ? "600 11px" : "500 9.5px"} ${FONT_STD}`;
          ctx.textAlign = "center";
          ctx.fillText(`${bar.val.toFixed(1)}%`, topC.sx, topC.sy);
        }
      }

      // X axis labels
      ctx.font = `11px ${FONT_STD}`;
      ctx.fillStyle = th.ink2;
      ctx.textAlign = "center";
      xCats.forEach((lbl, xi) => {
        const gx = (xi - (nx - 1) / 2) * 1.10;
        const p = P(gx, ySpan + 0.96, 0);
        ctx.fillText(lbl, p.sx, p.sy + 4);
      });

      // Legend (Top Left)
      let lx = 14, ly = 18;
      yCats.forEach((lbl, yi) => {
        ctx.fillStyle = palette[yi % palette.length];
        ctx.beginPath(); ctx.roundRect ? ctx.roundRect(lx, ly - 8, 10, 10, 3) : ctx.fillRect(lx, ly - 8, 10, 10); ctx.fill();
        ctx.fillStyle = th.ink2;
        ctx.font = `11.5px ${FONT_STD}`;
        ctx.textAlign = "left";
        ctx.fillText(lbl, lx + 15, ly + 1);
        lx += ctx.measureText(lbl).width + 32;
      });

      if (opts.onHover) {
        if (hovered) {
          opts.onHover({
            title: `${xCats[hovered.xi]} · ${yCats[hovered.yi]}`,
            lines: [
              { label: "实测净省点数率", value: `${hovered.val.toFixed(2)}%` },
              { label: "约束条件", value: "δ = 2.0% 留出期" }
            ]
          }, st.clientX, st.clientY);
        } else if (st.mx > -999) {
          opts.onHover(null);
        }
      }
    }

    function tick() {
      if (st.dead) return;
      let dirty = false;
      if (st.prog < 1) {
        st.prog = Math.min(1, st.prog + 0.045);
        dirty = true;
      }
      if (st.autoSpin) {
        st.yaw += 0.0055;
        dirty = true;
      } else if (Math.abs(st.vx) > 0.0004 || Math.abs(st.vy) > 0.0004) {
        st.yaw += st.vx;
        st.pitch = Math.max(0.22, Math.min(1.18, st.pitch + st.vy));
        st.vx *= 0.91;
        st.vy *= 0.91;
        dirty = true;
      }
      if (dirty) draw();
      rafId = requestAnimationFrame(tick);
    }

    const unbind = attachOrbitHandlers(canvas, st, draw);
    const ro = new ResizeObserver(draw);
    ro.observe(canvas.parentElement || canvas);
    draw();
    rafId = requestAnimationFrame(tick);

    return {
      update(nd) { curData = nd; st.prog = isReducedMotion() ? 1 : 0; draw(); },
      setTheme() { draw(); },
      setAutoSpin(on) { st.autoSpin = Boolean(on); },
      resetView() { st.yaw = defYaw; st.pitch = defPitch; st.vx = 0; st.vy = 0; draw(); },
      destroy() { st.dead = true; cancelAnimationFrame(rafId); unbind(); ro.disconnect(); }
    };
  }

  // =========================================================================
  // 2. 3D 立体挤压饼图 (Pie3D) — 真实侧面弧壁 + 点击/悬停径向弹簧弹射
  // =========================================================================
  function mountPie3D(canvas, data, opts = {}) {
    const defYaw = -0.35, defTilt = 0.56;
    const st = { yaw: defYaw, pitch: defTilt, vx: 0, vy: 0, mx: -9999, my: -9999, clientX: 0, clientY: 0, mode: "mode_a", prog: isReducedMotion() ? 1 : 0, hoverIdx: -1, explodes: [], autoSpin: false, dead: false };
    let curData = data;
    let rafId = null;

    function getSlices() {
      const raw = (st.mode === "legacy" && curData.legacy_e8_slices) ? curData.legacy_e8_slices : (curData.slices || []);
      return raw.filter((s) => s.value > 0);
    }

    function draw() {
      if (st.dead) return;
      const { ctx, w, h } = setupCanvas(canvas);
      const th = getThemeColors();
      ctx.clearRect(0, 0, w, h);

      const slices = getSlices();
      const total = slices.reduce((a, s) => a + s.value, 0) || 100;
      while (st.explodes.length < slices.length) st.explodes.push(0);

      const rx = Math.min(w * 0.30, h * 0.36);
      const tilt = Math.max(0.36, Math.min(0.78, st.pitch));
      const ry = rx * tilt;
      const depth = Math.max(20, rx * 0.24);
      const cx = w * 0.48;
      const cy = h * 0.48;
      const sweep = Math.PI * 2 * (1 - Math.pow(1 - st.prog, 3));

      let curAng = st.yaw;
      const arcs = slices.map((s, idx) => {
        const a0 = curAng;
        const span = (s.value / total) * sweep;
        const a1 = a0 + span;
        curAng = a1;
        const mid = (a0 + a1) / 2;
        return { idx, s, a0, a1, mid, expl: st.explodes[idx] || 0 };
      });

      // Hit test against top ellipse
      let hitIdx = -1;
      for (const a of arcs) {
        const ox = Math.cos(a.mid) * a.expl;
        const oy = Math.sin(a.mid) * a.expl * tilt;
        const dx = (st.mx - (cx + ox)) / rx;
        const dy = (st.my - (cy + oy)) / ry;
        if (dx * dx + dy * dy <= 1.02) {
          let ang = Math.atan2(dy, dx);
          // normalize ang into [a.a0, a.a0 + 2pi)
          while (ang < a.a0) ang += Math.PI * 2;
          while (ang >= a.a0 + Math.PI * 2) ang -= Math.PI * 2;
          if (ang <= a.a1) hitIdx = a.idx;
        }
      }
      st.hoverIdx = hitIdx;

      // Soft ambient drop shadow beneath 3D pie
      ctx.save();
      ctx.beginPath();
      ctx.ellipse(cx, cy + depth + 12, rx * 0.96, ry * 0.94, 0, 0, Math.PI * 2);
      ctx.fillStyle = th.isDark ? "rgba(0,0,0,0.45)" : "rgba(15,23,42,0.12)";
      ctx.fill();
      ctx.restore();

      // Draw extruded 3D side walls in small angular strips sorted back-to-front
      const strips = [];
      for (const a of arcs) {
        const ox = Math.cos(a.mid) * a.expl;
        const oy = Math.sin(a.mid) * a.expl * tilt;
        const steps = Math.max(8, Math.ceil((a.a1 - a.a0) / 0.06));
        for (let k = 0; k < steps; k++) {
          const t0 = a.a0 + (a.a1 - a.a0) * (k / steps);
          const t1 = a.a0 + (a.a1 - a.a0) * ((k + 1) / steps);
          const tm = (t0 + t1) / 2;
          strips.push({
            sinDepth: Math.sin(tm),
            t0, t1, tm, ox, oy, color: a.s.color, hover: a.idx === hitIdx
          });
        }
      }
      strips.sort((a, b) => a.sinDepth - b.sinDepth);

      for (const sp of strips) {
        if (sp.sinDepth < -0.15) continue; // hidden back curve
        const x0 = cx + sp.ox + Math.cos(sp.t0) * rx, y0 = cy + sp.oy + Math.sin(sp.t0) * ry;
        const x1 = cx + sp.ox + Math.cos(sp.t1) * rx, y1 = cy + sp.oy + Math.sin(sp.t1) * ry;
        const light = -0.32 + 0.20 * Math.cos(sp.tm - 0.8) + (sp.hover ? 0.12 : 0);
        ctx.beginPath();
        ctx.moveTo(x0, y0); ctx.lineTo(x1, y1);
        ctx.lineTo(x1, y1 + depth); ctx.lineTo(x0, y0 + depth);
        ctx.closePath();
        ctx.fillStyle = shadeColor(sp.color, light);
        ctx.fill();
      }

      // Draw top faces + inner cut walls
      const sortedTops = arcs.slice().sort((a, b) => Math.sin(a.mid) - Math.sin(b.mid));
      for (const a of sortedTops) {
        const ox = Math.cos(a.mid) * a.expl;
        const oy = Math.sin(a.mid) * a.expl * tilt;
        const isH = a.idx === hitIdx;

        // Cut walls if exploded
        if (a.expl > 0.5) {
          [a.a0, a.a1].forEach((edgeAng) => {
            const ex = cx + ox + Math.cos(edgeAng) * rx;
            const ey = cy + oy + Math.sin(edgeAng) * ry;
            ctx.beginPath();
            ctx.moveTo(cx + ox, cy + oy);
            ctx.lineTo(ex, ey);
            ctx.lineTo(ex, ey + depth);
            ctx.lineTo(cx + ox, cy + oy + depth);
            ctx.closePath();
            ctx.fillStyle = shadeColor(a.s.color, -0.35);
            ctx.fill();
          });
        }

        // Top glossy sector
        ctx.beginPath();
        ctx.moveTo(cx + ox, cy + oy);
        ctx.ellipse(cx + ox, cy + oy, rx, ry, 0, a.a0, a.a1);
        ctx.closePath();
        const grad = ctx.createRadialGradient(cx + ox - rx * 0.25, cy + oy - ry * 0.25, 8, cx + ox, cy + oy, rx * 1.1);
        grad.addColorStop(0, shadeColor(a.s.color, isH ? 0.34 : 0.22));
        grad.addColorStop(1, shadeColor(a.s.color, isH ? 0.05 : -0.08));
        ctx.fillStyle = grad;
        ctx.fill();
        ctx.strokeStyle = th.isDark ? "rgba(255,255,255,0.28)" : "rgba(255,255,255,0.85)";
        ctx.lineWidth = 1.4;
        ctx.stroke();

        // Percentage badge on slice
        const lx = cx + ox + Math.cos(a.mid) * rx * 0.62;
        const ly = cy + oy + Math.sin(a.mid) * ry * 0.62;
        ctx.fillStyle = "#FFFFFF";
        ctx.font = `600 12px ${FONT_STD}`;
        ctx.textAlign = "center";
        ctx.fillText(`${a.s.value.toFixed(2)}%`, lx, ly + 4);
      }

      // Bottom clean legend (auto-wrap for narrow mobile/split screens)
      ctx.font = `11px ${FONT_STD}`;
      const rows = [];
      let curRow = [], curW = 0;
      slices.forEach((s) => {
        const label = `${s.name} (${s.value}%)`;
        const iw = ctx.measureText(label).width + 26;
        if (curRow.length && curW + iw > w - 20) { rows.push({ items: curRow, width: curW }); curRow = []; curW = 0; }
        curRow.push({ s, label, iw });
        curW += iw;
      });
      if (curRow.length) rows.push({ items: curRow, width: curW });
      rows.forEach((row, rIdx) => {
        const ly = h - 12 - (rows.length - 1 - rIdx) * 18;
        let lx = Math.max(12, (w - row.width) * 0.5);
        row.items.forEach(({ s, label, iw }) => {
          ctx.fillStyle = s.color;
          ctx.beginPath(); ctx.arc(lx + 5, ly - 3.5, 4.2, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = th.ink2;
          ctx.textAlign = "left";
          ctx.fillText(label, lx + 13, ly);
          lx += iw;
        });
      });

      if (opts.onHover) {
        if (hitIdx >= 0) {
          const sl = slices[hitIdx];
          opts.onHover({
            title: st.mode === "mode_a" ? "Mode A-60 精确日界分流" : "原研究 E8 盲回退结构",
            lines: [
              { label: sl.name, value: `${sl.value.toFixed(2)}%` },
              { label: "实测样本量", value: "69,257 光伏产消户-日" }
            ]
          }, st.clientX, st.clientY);
        } else if (st.mx > -999) {
          opts.onHover(null);
        }
      }
    }

    function tick() {
      if (st.dead) return;
      let dirty = false;
      if (st.prog < 1) { st.prog = Math.min(1, st.prog + 0.05); dirty = true; }
      if (st.autoSpin) { st.yaw += 0.006; dirty = true; }
      else if (Math.abs(st.vx) > 0.0004 || Math.abs(st.vy) > 0.0004) {
        st.yaw += st.vx;
        st.pitch = Math.max(0.36, Math.min(0.78, st.pitch + st.vy));
        st.vx *= 0.91; st.vy *= 0.91;
        dirty = true;
      }
      for (let i = 0; i < st.explodes.length; i++) {
        const target = (i === st.hoverIdx) ? 14 : (i === 1 ? 6 : 0);
        const diff = target - st.explodes[i];
        if (Math.abs(diff) > 0.15) {
          st.explodes[i] += diff * (isReducedMotion() ? 1 : 0.22);
          dirty = true;
        }
      }
      if (dirty) draw();
      rafId = requestAnimationFrame(tick);
    }

    const unbind = attachOrbitHandlers(canvas, st, draw);
    const ro = new ResizeObserver(draw);
    ro.observe(canvas.parentElement || canvas);
    draw();
    rafId = requestAnimationFrame(tick);

    return {
      update(nd) { curData = nd; st.prog = isReducedMotion() ? 1 : 0; draw(); },
      setMode(m) { st.mode = m; st.prog = isReducedMotion() ? 1 : 0.25; draw(); },
      setTheme() { draw(); },
      setAutoSpin(on) { st.autoSpin = Boolean(on); },
      resetView() { st.yaw = defYaw; st.pitch = defTilt; st.vx = 0; st.vy = 0; draw(); },
      destroy() { st.dead = true; cancelAnimationFrame(rafId); unbind(); ro.disconnect(); }
    };
  }

  // =========================================================================
  // 3. 3D 立体误差地形曲面图 (Surface3D)
  // =========================================================================
  function mountSurface3D(canvas, data, opts = {}) {
    const defYaw = -0.68, defPitch = 0.52;
    const st = { yaw: defYaw, pitch: defPitch, vx: 0, vy: 0, mx: -9999, my: -9999, clientX: 0, clientY: 0, prog: isReducedMotion() ? 1 : 0, autoSpin: false, dead: false };
    let curData = data;
    let rafId = null;

    function sampleBilinear(grid, u, v) {
      const ny = grid.length, nx = grid[0].length;
      const fy = u * (ny - 1), fx = v * (nx - 1);
      const y0 = Math.floor(fy), y1 = Math.min(ny - 1, y0 + 1);
      const x0 = Math.floor(fx), x1 = Math.min(nx - 1, x0 + 1);
      const ty = fy - y0, tx = fx - x0;
      const a = grid[y0][x0] * (1 - tx) + grid[y0][x1] * tx;
      const b = grid[y1][x0] * (1 - tx) + grid[y1][x1] * tx;
      return a * (1 - ty) + b * ty;
    }

    function draw() {
      if (st.dead) return;
      const { ctx, w, h } = setupCanvas(canvas);
      const th = getThemeColors();
      ctx.clearRect(0, 0, w, h);

      const grid = curData.grid || [[1, 2], [3, 4]];
      const xInts = curData.x_intervals_min || [30, 60, 120, 240];
      const yGrps = curData.y_groups || [];
      let maxVal = 0, peakRow = grid.length - 1, peakCol = grid[0].length - 1;
      grid.forEach((row, ri) => row.forEach((v, ci) => {
        if (v > maxVal) { maxVal = v; peakRow = ri; peakCol = ci; }
      }));
      maxVal = Math.max(maxVal, 1);

      const scale = Math.min(w, h) * (w < 460 ? 0.122 : 0.140);
      const cx = w * 0.50;
      const cy = h * 0.64;
      const P = (x, y, z) => project3D(x, y, z, st.yaw, st.pitch, scale, cx, cy);
      const zScale = 2.35 / maxVal * (1 - Math.pow(1 - st.prog, 3));

      // Floor plane
      const b0 = P(-2.2, -2.0, 0), b1 = P(2.2, -2.0, 0), b2 = P(2.2, 2.0, 0), b3 = P(-2.2, 2.0, 0);
      ctx.beginPath();
      ctx.moveTo(b0.sx, b0.sy); ctx.lineTo(b1.sx, b1.sy); ctx.lineTo(b2.sx, b2.sy); ctx.lineTo(b3.sx, b3.sy);
      ctx.closePath();
      ctx.fillStyle = th.isDark ? "rgba(255,255,255,0.03)" : "rgba(15,23,42,0.025)";
      ctx.fill();
      ctx.strokeStyle = th.grid;
      ctx.stroke();

      // Z-Axis vertical height scale (0% / 4% / 8% / 12% / 16%) with back reference planes
      const zTicks = [0, 4, 8, 12, 16];
      const zAxisBase = P(-2.2, -2.0, 0);
      const zAxisTop = P(-2.2, -2.0, 16.5 * zScale);
      ctx.beginPath();
      ctx.moveTo(zAxisBase.sx, zAxisBase.sy);
      ctx.lineTo(zAxisTop.sx, zAxisTop.sy);
      ctx.strokeStyle = th.ink3;
      ctx.lineWidth = 1.1;
      ctx.stroke();
      zTicks.forEach((zv) => {
        const zp = P(-2.2, -2.0, zv * zScale);
        const zpX = P(2.2, -2.0, zv * zScale);
        const zpY = P(-2.2, 2.0, zv * zScale);
        ctx.beginPath();
        ctx.moveTo(zp.sx, zp.sy); ctx.lineTo(zpX.sx, zpX.sy);
        ctx.moveTo(zp.sx, zp.sy); ctx.lineTo(zpY.sx, zpY.sy);
        ctx.strokeStyle = th.grid;
        ctx.lineWidth = 0.8;
        ctx.stroke();
        ctx.fillStyle = th.ink2;
        ctx.font = `10.5px ${FONT_STD}`;
        ctx.textAlign = "right";
        ctx.fillText(`${zv}%`, zp.sx - 6, zp.sy + 3.5);
      });

      // Subdivide mesh to 14 x 11 smooth surface quads
      const N = 14, M = 11;
      const quads = [];
      for (let i = 0; i < N; i++) {
        for (let j = 0; j < M; j++) {
          const u0 = i / N, u1 = (i + 1) / N;
          const v0 = j / M, v1 = (j + 1) / M;
          const x0 = -2.0 + v0 * 4.0, x1 = -2.0 + v1 * 4.0;
          const y0 = -1.8 + u0 * 3.6, y1 = -1.8 + u1 * 3.6;
          const z00 = sampleBilinear(grid, u0, v0);
          const z10 = sampleBilinear(grid, u0, v1);
          const z11 = sampleBilinear(grid, u1, v1);
          const z01 = sampleBilinear(grid, u1, v0);
          const p00 = P(x0, y0, z00 * zScale);
          const p10 = P(x1, y0, z10 * zScale);
          const p11 = P(x1, y1, z11 * zScale);
          const p01 = P(x0, y1, z01 * zScale);
          const zAvg = (z00 + z10 + z11 + z01) * 0.25;
          const depth = (p00.depth + p10.depth + p11.depth + p01.depth) * 0.25;
          const yi = Math.min(yGrps.length - 1, Math.round(((u0 + u1) * 0.5) * (yGrps.length - 1)));
          const xi = Math.min(xInts.length - 1, Math.round(((v0 + v1) * 0.5) * (xInts.length - 1)));
          quads.push({ pts: [p00, p10, p11, p01], zAvg, depth, yi, xi });
        }
      }
      quads.sort((a, b) => b.depth - a.depth);

      let hovered = null;
      for (const q of quads) {
        const hit = pointInPoly(st.mx, st.my, q.pts);
        if (hit) hovered = q;
        ctx.beginPath();
        q.pts.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p.sx, p.sy) : ctx.lineTo(p.sx, p.sy)));
        ctx.closePath();
        const col = heatColor(q.zAvg / maxVal);
        ctx.fillStyle = hit ? shadeColor(col, 0.25) : col;
        ctx.globalAlpha = hit ? 0.98 : 0.88;
        ctx.fill();
        ctx.globalAlpha = 1;
        ctx.strokeStyle = th.isDark ? "rgba(255,255,255,0.18)" : "rgba(255,255,255,0.52)";
        ctx.lineWidth = hit ? 1.3 : 0.65;
        ctx.stroke();
      }

      // Peak height flag pin at actual global maximum grid coordinate
      const peakX = -2.0 + (peakCol / Math.max(grid[0].length - 1, 1)) * 4.0;
      const peakY = -1.8 + (peakRow / Math.max(grid.length - 1, 1)) * 3.6;
      const peakP = P(peakX, peakY, maxVal * zScale);
      const flagTop = P(peakX, peakY, (maxVal + 2.6) * zScale);
      ctx.beginPath();
      ctx.moveTo(peakP.sx, peakP.sy);
      ctx.lineTo(flagTop.sx, flagTop.sy);
      ctx.strokeStyle = th.red;
      ctx.lineWidth = 1.5;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(peakP.sx, peakP.sy, 3.6, 0, Math.PI * 2);
      ctx.fillStyle = th.red;
      ctx.fill();
      const peakLabel = `峰值 ${maxVal.toFixed(2)}%`;
      ctx.font = `600 11px ${FONT_STD}`;
      const plW = ctx.measureText(peakLabel).width + 14;
      const plX = Math.min(w - plW - 8, Math.max(8, flagTop.sx - plW * 0.5));
      const plY = Math.max(26, flagTop.sy - 20);
      ctx.fillStyle = th.red;
      ctx.beginPath();
      ctx.roundRect ? ctx.roundRect(plX, plY, plW, 20, 6) : ctx.fillRect(plX, plY, plW, 20);
      ctx.fill();
      ctx.fillStyle = "#FFFFFF";
      ctx.textAlign = "center";
      ctx.fillText(peakLabel, plX + plW * 0.5, plY + 13.5);

      // Axis captions pushed outward so they never overlap the 3D surface peaks
      ctx.font = `10.5px ${FONT_STD}`;
      ctx.fillStyle = th.ink2;
      ctx.textAlign = "center";
      xInts.forEach((iv, k) => {
        const vx = -2.0 + (k / (xInts.length - 1)) * 4.0;
        const p = P(vx, 2.32, 0);
        ctx.fillText(`${iv}m`, p.sx, p.sy + 4);
      });
      ctx.textAlign = "left";
      [0, 2, 5].forEach((idx) => {
        if (!yGrps[idx]) return;
        const vy = -1.8 + (idx / (yGrps.length - 1)) * 3.6;
        const p = P(2.55, vy, 0);
        ctx.fillText(yGrps[idx], Math.min(w - 58, p.sx + 4), p.sy + 3);
      });

      // Colorbar legend top-right
      const cbW = 110, cbH = 7, cbX = w - cbW - 16, cbY = 14;
      const gBar = ctx.createLinearGradient(cbX, 0, cbX + cbW, 0);
      gBar.addColorStop(0, "#10B981"); gBar.addColorStop(0.35, "#0EA5E9");
      gBar.addColorStop(0.7, "#F59E0B"); gBar.addColorStop(1, "#F43F5E");
      ctx.fillStyle = gBar;
      ctx.fillRect(cbX, cbY, cbW, cbH);
      ctx.fillStyle = th.ink3;
      ctx.font = `10px ${FONT_STD}`;
      ctx.textAlign = "left"; ctx.fillText("0.4%", cbX, cbY + 19);
      ctx.textAlign = "right"; ctx.fillText(`${maxVal.toFixed(1)}%`, cbX + cbW, cbY + 19);

      if (opts.onHover) {
        if (hovered) {
          const exact = grid[hovered.yi][hovered.xi];
          opts.onHover({
            title: `${yGrps[hovered.yi]} · ${xInts[hovered.xi]} min`,
            lines: [
              { label: "实测复合梯形 P95 误差", value: `${exact.toFixed(3)}%` },
              { label: "曲面插值高度", value: `${hovered.zAvg.toFixed(2)}%` }
            ]
          }, st.clientX, st.clientY);
        } else if (st.mx > -999) {
          opts.onHover(null);
        }
      }
    }

    function tick() {
      if (st.dead) return;
      let dirty = false;
      if (st.prog < 1) { st.prog = Math.min(1, st.prog + 0.045); dirty = true; }
      if (st.autoSpin) { st.yaw += 0.005; dirty = true; }
      else if (Math.abs(st.vx) > 0.0004 || Math.abs(st.vy) > 0.0004) {
        st.yaw += st.vx;
        st.pitch = Math.max(0.24, Math.min(1.16, st.pitch + st.vy));
        st.vx *= 0.91; st.vy *= 0.91;
        dirty = true;
      }
      if (dirty) draw();
      rafId = requestAnimationFrame(tick);
    }

    const unbind = attachOrbitHandlers(canvas, st, draw);
    const ro = new ResizeObserver(draw);
    ro.observe(canvas.parentElement || canvas);
    draw();
    rafId = requestAnimationFrame(tick);

    return {
      update(nd) { curData = nd; st.prog = isReducedMotion() ? 1 : 0; draw(); },
      setTheme() { draw(); },
      setAutoSpin(on) { st.autoSpin = Boolean(on); },
      resetView() { st.yaw = defYaw; st.pitch = defPitch; st.vx = 0; st.vy = 0; draw(); },
      destroy() { st.dead = true; cancelAnimationFrame(rafId); unbind(); ro.disconnect(); }
    };
  }

  // =========================================================================
  // 4. 多系列平滑折线图 (MultiLine)
  // =========================================================================
  function mountMultiLine(canvas, data, opts = {}) {
    let curData = data;
    let mx = -9999, clientX = 0, clientY = 0;

    function draw() {
      const { ctx, w, h } = setupCanvas(canvas);
      const th = getThemeColors();
      ctx.clearRect(0, 0, w, h);

      const labels = curData.x_labels || [];
      const series = curData.series || [];
      if (!labels.length || !series.length) return;
      const palette = [th.accent, th.green, th.amber];

      const padL = 48, padR = 20, padT = 34, padB = 34;
      const pw = w - padL - padR, ph = h - padT - padB;
      let maxV = 0;
      series.forEach((s) => s.values.forEach((v) => { if (v > maxV) maxV = v; }));
      maxV = Math.max(maxV * 1.15, 0.5);

      const xOf = (i) => padL + (i / Math.max(labels.length - 1, 1)) * pw;
      const yOf = (v) => padT + ph - (v / maxV) * ph;

      // Grid lines
      for (let k = 0; k <= 4; k++) {
        const v = (k / 4) * maxV;
        const y = yOf(v);
        ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y);
        ctx.strokeStyle = th.grid; ctx.lineWidth = 1; ctx.stroke();
        ctx.fillStyle = th.ink3;
        ctx.font = `10.5px ${FONT_STD}`;
        ctx.textAlign = "right";
        ctx.fillText(v.toFixed(2) + "%", padL - 7, y + 3.5);
      }

      // X labels
      ctx.fillStyle = th.ink2;
      ctx.font = `11px ${FONT_STD}`;
      ctx.textAlign = "center";
      labels.forEach((lbl, i) => ctx.fillText(lbl, xOf(i), h - 12));

      // Hover nearest index
      let hoverI = -1;
      if (mx >= padL - 12 && mx <= w - padR + 12) {
        let best = 1e9;
        labels.forEach((_, i) => {
          const d = Math.abs(mx - xOf(i));
          if (d < best) { best = d; hoverI = i; }
        });
      }

      // Series lines + soft gradient fill
      series.forEach((s, si) => {
        const col = palette[si % palette.length];
        const pts = s.values.map((v, i) => ({ x: xOf(i), y: yOf(v) }));

        // Gradient fill
        ctx.beginPath();
        ctx.moveTo(pts[0].x, padT + ph);
        pts.forEach((p) => ctx.lineTo(p.x, p.y));
        ctx.lineTo(pts[pts.length - 1].x, padT + ph);
        ctx.closePath();
        const g = ctx.createLinearGradient(0, padT, 0, padT + ph);
        g.addColorStop(0, rgba(col, th.isDark ? 0.22 : 0.16));
        g.addColorStop(1, rgba(col, 0.0));
        ctx.fillStyle = g;
        ctx.fill();

        // Stroke
        ctx.beginPath();
        pts.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
        ctx.strokeStyle = col;
        ctx.lineWidth = 2.2;
        ctx.lineJoin = "round";
        ctx.stroke();

        // Points
        pts.forEach((p, i) => {
          const isH = i === hoverI;
          ctx.beginPath();
          ctx.arc(p.x, p.y, isH ? 5.2 : 3.2, 0, Math.PI * 2);
          ctx.fillStyle = isH ? col : th.surface;
          ctx.fill();
          ctx.strokeStyle = col;
          ctx.lineWidth = 2;
          ctx.stroke();
        });
      });

      // Crosshair
      if (hoverI >= 0) {
        const hx = xOf(hoverI);
        ctx.beginPath(); ctx.setLineDash([4, 4]);
        ctx.moveTo(hx, padT); ctx.lineTo(hx, padT + ph);
        ctx.strokeStyle = th.ink3; ctx.lineWidth = 1; ctx.stroke();
        ctx.setLineDash([]);
        if (opts.onHover) {
          opts.onHover({
            title: `多日滑动核算窗口：${labels[hoverI]}`,
            lines: series.map((s) => ({ label: s.name, value: `${s.values[hoverI].toFixed(4)}%` }))
          }, clientX, clientY);
        }
      } else if (opts.onHover && mx > -999) {
        opts.onHover(null);
      }

      // Legend top-right
      let lx = padL;
      series.forEach((s, si) => {
        const col = palette[si % palette.length];
        ctx.fillStyle = col;
        ctx.fillRect(lx, 12, 12, 3);
        ctx.fillStyle = th.ink2;
        ctx.font = `11px ${FONT_STD}`;
        ctx.textAlign = "left";
        ctx.fillText(s.name, lx + 17, 17);
        lx += ctx.measureText(s.name).width + 36;
      });
    }

    const onMove = (e) => {
      const r = canvas.getBoundingClientRect();
      mx = e.clientX - r.left; clientX = e.clientX; clientY = e.clientY; draw();
    };
    const onLeave = () => { mx = -9999; draw(); opts.onHover && opts.onHover(null); };
    canvas.addEventListener("pointermove", onMove);
    canvas.addEventListener("pointerleave", onLeave);
    const ro = new ResizeObserver(draw);
    ro.observe(canvas.parentElement || canvas);
    draw();

    return {
      update(nd) { curData = nd; draw(); },
      setTheme() { draw(); },
      destroy() { canvas.removeEventListener("pointermove", onMove); canvas.removeEventListener("pointerleave", onLeave); ro.disconnect(); }
    };
  }

  // =========================================================================
  // 5. 15 台区静态 vs 动态覆盖对比柱状图 (AreaCoverage)
  // =========================================================================
  function mountAreaCoverage(canvas, rows, opts = {}) {
    let curRows = rows || [];
    let mx = -9999, clientX = 0, clientY = 0;

    function draw() {
      const { ctx, w, h } = setupCanvas(canvas);
      const th = getThemeColors();
      ctx.clearRect(0, 0, w, h);
      if (!curRows.length) return;

      const padL = 44, padR = 16, padT = 32, padB = 34;
      const pw = w - padL - padR, ph = h - padT - padB;
      const yMin = 60, yMax = 102;
      const yOf = (v) => padT + ph - ((Math.max(yMin, v) - yMin) / (yMax - yMin)) * ph;

      // Grid
      [60, 70, 80, 90, 100].forEach((v) => {
        const y = yOf(v);
        ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y);
        ctx.strokeStyle = th.grid; ctx.stroke();
        ctx.fillStyle = th.ink3; ctx.font = `10.5px ${FONT_STD}`; ctx.textAlign = "right";
        ctx.fillText(v + "%", padL - 6, y + 3.5);
      });

      // 95% target dashed line
      const y95 = yOf(95);
      ctx.beginPath(); ctx.setLineDash([5, 4]);
      ctx.moveTo(padL, y95); ctx.lineTo(w - padR, y95);
      ctx.strokeStyle = th.amber; ctx.lineWidth = 1.2; ctx.stroke();
      ctx.setLineDash([]);

      const groupW = pw / curRows.length;
      const barW = Math.max(4, Math.min(11, groupW * 0.34));
      let hitRow = null;

      curRows.forEach((row, i) => {
        const gx = padL + i * groupW + groupW * 0.5;
        const isH = Math.abs(mx - gx) <= groupW * 0.48;
        if (isH) hitRow = row;

        if (isH) {
          ctx.fillStyle = rgba(th.accent, 0.08);
          ctx.fillRect(padL + i * groupW, padT, groupW, ph);
        }

        // Static LOAO bar
        const yS = yOf(row.static_cov);
        ctx.fillStyle = row.static_cov < 90 ? th.red : rgba(th.ink3, 0.55);
        ctx.fillRect(gx - barW - 1, yS, barW, padT + ph - yS);

        // Dynamic Cold Start bar
        const yD = yOf(row.dynamic_cov);
        ctx.fillStyle = th.green;
        ctx.fillRect(gx + 1, yD, barW, padT + ph - yD);

        // X label
        ctx.fillStyle = row.area === "T007" ? th.accent : th.ink3;
        ctx.font = `${row.area === "T007" ? "600 " : ""}9.5px ${FONT_STD}`;
        ctx.textAlign = "center";
        ctx.fillText(row.area, gx, h - 12);
      });

      // Legend
      ctx.fillStyle = rgba(th.ink3, 0.65); ctx.fillRect(padL, 11, 10, 8);
      ctx.fillStyle = th.ink2; ctx.font = `11px ${FONT_STD}`; ctx.textAlign = "left";
      ctx.fillText("静态固定阈值 (LOAO)", padL + 14, 19);
      ctx.fillStyle = th.green; ctx.fillRect(padL + 140, 11, 10, 8);
      ctx.fillStyle = th.ink2; ctx.fillText("户数自适配动态带", padL + 154, 19);
      ctx.fillStyle = th.amber; ctx.fillRect(padL + 266, 14, 12, 2);
      ctx.fillStyle = th.ink2; ctx.fillText("95% 达标线", padL + 282, 19);

      if (opts.onHover) {
        if (hitRow) {
          opts.onHover({
            title: `台区 ${hitRow.area}（中位户数 ${hitRow.nhh} 户）`,
            lines: [
              { label: "静态 LOAO 覆盖率", value: `${hitRow.static_cov}%` },
              { label: "动态置信带覆盖率", value: `${hitRow.dynamic_cov}%` }
            ]
          }, clientX, clientY);
        } else if (mx > -999) {
          opts.onHover(null);
        }
      }
    }

    const onMove = (e) => { const r = canvas.getBoundingClientRect(); mx = e.clientX - r.left; clientX = e.clientX; clientY = e.clientY; draw(); };
    const onLeave = () => { mx = -9999; draw(); opts.onHover && opts.onHover(null); };
    canvas.addEventListener("pointermove", onMove);
    canvas.addEventListener("pointerleave", onLeave);
    const ro = new ResizeObserver(draw);
    ro.observe(canvas.parentElement || canvas);
    draw();

    return {
      update(nr) { curRows = nr || []; draw(); },
      setTheme() { draw(); },
      destroy() { canvas.removeEventListener("pointermove", onMove); canvas.removeEventListener("pointerleave", onLeave); ro.disconnect(); }
    };
  }

  // =========================================================================
  // 6. 日界半窗示波器 (Oscilloscope)
  // =========================================================================
  function mountOscilloscope(canvas, simData, opts = {}) {
    let cur = simData;
    let mx = -9999, clientX = 0, clientY = 0;

    function draw() {
      const { ctx, w, h } = setupCanvas(canvas);
      const th = getThemeColors();
      ctx.clearRect(0, 0, w, h);
      if (!cur || !cur.series) return;

      const { t_ext, p_pos_ext, p_neg_ext, t_coarse, nodes_coarse } = cur.series;
      const hw = cur.half_window_h || 0.5;
      const padL = 48, padR = 20, padT = 30, padB = 34;
      const pw = w - padL - padR, ph = h - padT - padB;
      const tMin = t_ext[0], tMax = t_ext[t_ext.length - 1];
      let pMax = 0.5;
      p_pos_ext.forEach((v) => { if (v > pMax) pMax = v; });
      p_neg_ext.forEach((v) => { if (v > pMax) pMax = v; });
      pMax *= 1.15;

      const xOf = (t) => padL + ((t - tMin) / (tMax - tMin)) * pw;
      const yOf = (p) => padT + ph - (p / pMax) * ph;

      // Highlight boundary half-windows [-hw, +hw] and [24-hw, 24+hw]
      [0, 24].forEach((b) => {
        const x0 = xOf(b - hw), x1 = xOf(b + hw);
        ctx.fillStyle = rgba(th.amber, th.isDark ? 0.16 : 0.13);
        ctx.fillRect(x0, padT, x1 - x0, ph);
        const xb = xOf(b);
        ctx.beginPath(); ctx.setLineDash([4, 4]);
        ctx.moveTo(xb, padT); ctx.lineTo(xb, padT + ph);
        ctx.strokeStyle = th.amber; ctx.lineWidth = 1.4; ctx.stroke();
        ctx.setLineDash([]);
      });

      // Y grid
      for (let k = 0; k <= 4; k++) {
        const v = (k / 4) * pMax;
        const y = yOf(v);
        ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y);
        ctx.strokeStyle = th.grid; ctx.stroke();
        ctx.fillStyle = th.ink3; ctx.font = `10.5px ${FONT_STD}`; ctx.textAlign = "right";
        ctx.fillText(v.toFixed(1) + " kW", padL - 6, y + 3.5);
      }

      // X ticks
      ctx.fillStyle = th.ink2; ctx.font = `10.5px ${FONT_STD}`; ctx.textAlign = "center";
      [0, 4, 8, 12, 16, 20, 24].forEach((hr) => ctx.fillText(`${hr}:00`, xOf(hr), h - 12));

      // 15-min positive power area + line
      ctx.beginPath();
      ctx.moveTo(xOf(t_ext[0]), padT + ph);
      t_ext.forEach((t, i) => ctx.lineTo(xOf(t), yOf(p_pos_ext[i])));
      ctx.lineTo(xOf(t_ext[t_ext.length - 1]), padT + ph);
      ctx.closePath();
      const grad = ctx.createLinearGradient(0, padT, 0, padT + ph);
      grad.addColorStop(0, rgba(th.accent, th.isDark ? 0.28 : 0.20));
      grad.addColorStop(1, rgba(th.accent, 0.0));
      ctx.fillStyle = grad; ctx.fill();

      ctx.beginPath();
      t_ext.forEach((t, i) => (i === 0 ? ctx.moveTo(xOf(t), yOf(p_pos_ext[i])) : ctx.lineTo(xOf(t), yOf(p_pos_ext[i]))));
      ctx.strokeStyle = th.accent; ctx.lineWidth = 1.8; ctx.stroke();

      // Reverse PV curve if non-zero
      if (p_neg_ext.some((v) => v > 0.01)) {
        ctx.beginPath(); ctx.setLineDash([4, 3]);
        t_ext.forEach((t, i) => (i === 0 ? ctx.moveTo(xOf(t), yOf(p_neg_ext[i])) : ctx.lineTo(xOf(t), yOf(p_neg_ext[i]))));
        ctx.strokeStyle = th.green; ctx.lineWidth = 1.6; ctx.stroke();
        ctx.setLineDash([]);
      }

      // Coarse center-window nodes polyline
      ctx.beginPath();
      t_coarse.forEach((t, i) => (i === 0 ? ctx.moveTo(xOf(t), yOf(nodes_coarse[i])) : ctx.lineTo(xOf(t), yOf(nodes_coarse[i]))));
      ctx.strokeStyle = th.red; ctx.lineWidth = 2; ctx.stroke();
      t_coarse.forEach((t, i) => {
        ctx.beginPath(); ctx.arc(xOf(t), yOf(nodes_coarse[i]), 3.5, 0, Math.PI * 2);
        ctx.fillStyle = th.surface; ctx.fill();
        ctx.strokeStyle = th.red; ctx.lineWidth = 1.8; ctx.stroke();
      });

      // Legend
      const leg = [
        [th.accent, "15min 正向受电"],
        [th.green, "15min 光伏上网"],
        [th.red, `${cur.step_min}min 中心窗节点`],
        [th.amber, `日界半窗 ±${hw}h`]
      ];
      let lx = padL;
      leg.forEach(([c, name]) => {
        ctx.fillStyle = c; ctx.fillRect(lx, 11, 10, 4);
        ctx.fillStyle = th.ink2; ctx.font = `11px ${FONT_STD}`; ctx.textAlign = "left";
        ctx.fillText(name, lx + 14, 16);
        lx += ctx.measureText(name).width + 30;
      });

      // Hover cursor
      if (mx >= padL && mx <= w - padR) {
        const tHover = tMin + ((mx - padL) / pw) * (tMax - tMin);
        let bestI = 0, bestD = 1e9;
        t_ext.forEach((t, i) => { const d = Math.abs(t - tHover); if (d < bestD) { bestD = d; bestI = i; } });
        const hx = xOf(t_ext[bestI]);
        ctx.beginPath(); ctx.setLineDash([3, 3]);
        ctx.moveTo(hx, padT); ctx.lineTo(hx, padT + ph);
        ctx.strokeStyle = th.ink3; ctx.stroke(); ctx.setLineDash([]);
        if (opts.onHover) {
          opts.onHover({
            title: `时刻 t = ${t_ext[bestI].toFixed(2)} h`,
            lines: [
              { label: "15min 正向受电", value: `${p_pos_ext[bestI].toFixed(3)} kW` },
              { label: "15min 光伏上网", value: `${p_neg_ext[bestI].toFixed(3)} kW` }
            ]
          }, clientX, clientY);
        }
      } else if (opts.onHover && mx > -999) {
        opts.onHover(null);
      }
    }

    const onMove = (e) => { const r = canvas.getBoundingClientRect(); mx = e.clientX - r.left; clientX = e.clientX; clientY = e.clientY; draw(); };
    const onLeave = () => { mx = -9999; draw(); opts.onHover && opts.onHover(null); };
    canvas.addEventListener("pointermove", onMove);
    canvas.addEventListener("pointerleave", onLeave);
    const ro = new ResizeObserver(draw);
    ro.observe(canvas.parentElement || canvas);
    draw();

    return {
      update(nd) { cur = nd; draw(); },
      setTheme() { draw(); },
      destroy() { canvas.removeEventListener("pointermove", onMove); canvas.removeEventListener("pointerleave", onLeave); ro.disconnect(); }
    };
  }

  global.GridCharts = {
    getThemeColors,
    mountBar3D,
    mountPie3D,
    mountSurface3D,
    mountMultiLine,
    mountAreaCoverage,
    mountOscilloscope
  };
})(window);
