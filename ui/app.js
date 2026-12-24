/* Qdek — Live 1:1 synced trackpad visualizer & calibration UI */

(() => {
  const EDGES = ["top", "bottom", "left", "right"];
  const CORNERS = ["top_left", "top_right", "bottom_left", "bottom_right"];
  const EDGE_LABEL = { top: "Top", bottom: "Bottom", left: "Left", right: "Right" };
  const CORNER_LABEL = {
    top_left: "Top-Left",
    top_right: "Top-Right",
    bottom_left: "Bottom-Left",
    bottom_right: "Bottom-Right",
  };
  const CORNER_SHORT = {
    top_left: "TL",
    top_right: "TR",
    bottom_left: "BL",
    bottom_right: "BR",
  };

  const state = {
    boot: null,
    config: null,
    device: {
      connected: false,
      name: "Precision Touchpad",
      physical_width_mm: 122.0,
      physical_height_mm: 77.0,
      aspect_ratio: 1.5844,
      report_rate_hz: 0,
      logical_max_x: 3831,
      logical_max_y: 2424,
      vendor_id: "0x0000",
      product_id: "0x0000",
    },
    frame: {
      contacts: [],
      button_down: false,
      engine: {
        armed: false,
        active_edge: null,
        active_corner: null,
        hover_zone: "idle",
        hover_edge: null,
        pulse: 0,
        pulse_edge: null,
        pulse_dir: 0,
      },
    },
    lastActionText: "—",
    view: "live",
    trails: [], // [{x, y, ts}] strictly for calibration seam visualization
    recordingKey: false,
    recordingPauseKey: false,
    worksStageStar: false,
    dragEdge: null, // interactive drag handle inside calibrate view
    guided: {
      active: false,
      step: 0,
      samples: { top: [], bottom: [], left: [], right: [] },
    },
  };

  let ws = null;
  let saveTimer = null;
  let pendingPatch = null;
  let toastTimer = null;

  const $ = (id) => document.getElementById(id);

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 2000);
  }

  function actionLabel(actionId) {
    const found = (state.boot?.actions || []).find((a) => a.id === actionId);
    return found ? found.label : actionId;
  }

  function buttonActionLabel(actionId) {
    const found = (state.boot?.button_actions || []).find((a) => a.id === actionId);
    return found ? found.label : actionId;
  }

  function shortButtonLabel(actionId) {
    const full = buttonActionLabel(actionId);
    return full
      .replace(/\s*\([^)]*\)/g, "")
      .replace("Screenshot Snip", "Snip")
      .replace("Previous Track", "Prev")
      .replace("Next Track", "Next")
      .replace("Play / Pause", "Play")
      .replace("Mute / Unmute", "Mute")
      .replace("Clipboard History", "ClipHist")
      .replace("Emoji Picker", "Emoji")
      .replace("Show Desktop", "Desktop")
      .replace("Task View", "Tasks")
      .replace("Toggle Fullscreen", "Fullscr");
  }

  function api() {
    return window.pywebview && window.pywebview.api;
  }

  function queueConfigPatch(patch, immediate = false) {
    // Optimistically apply locally for zero-lag sliders/toggles
    deepMerge(state.config, patch);
    if (!pendingPatch) pendingPatch = {};
    deepMerge(pendingPatch, patch);
    if (immediate) {
      clearTimeout(saveTimer);
      const toSend = pendingPatch;
      pendingPatch = null;
      flushConfigPatch(toSend);
      return;
    }
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      const toSend = pendingPatch;
      pendingPatch = null;
      if (toSend) flushConfigPatch(toSend);
    }, 90);
  }

  async function flushConfigPatch(patch) {
    if (!api()) return;
    try {
      const updated = await api().save_config(patch);
      state.config = updated;
      renderAllMeta();
    } catch (err) {
      console.error("save_config failed", err);
    }
  }

  function deepMerge(target, patch) {
    for (const [k, v] of Object.entries(patch)) {
      if (v && typeof v === "object" && !Array.isArray(v) && target[k] && typeof target[k] === "object") {
        deepMerge(target[k], v);
      } else {
        target[k] = v;
      }
    }
  }

  // ---------- Bootstrap & WebSocket ----------

  async function init() {
    if (!api()) {
      setTimeout(init, 60);
      return;
    }
    const boot = await api().get_bootstrap();
    state.boot = boot;
    state.config = boot.config;
    if (boot.device) state.device = boot.device;

    bindNavigation();
    bindCalibrationUI();
    bindControlsUI();
    bindSystemUI();
    bindAboutUI();
    bindCloseModal();
    renderAllMeta();
    renderControlsView();
    renderSystemView();
    connectWS(boot.ws_port);
    requestAnimationFrame(renderLoop);
  }

  function connectWS(port) {
    if (!port) return;
    try {
      ws = new WebSocket(`ws://127.0.0.1:${port}`);
      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(evt.data);
          if (msg.type === "frame") {
            state.frame = msg;
            if (msg.device) state.device = msg.device;
            if (typeof msg.enabled === "boolean") state.config.enabled = msg.enabled;

            const now = performance.now();
            if (msg.contacts?.length && state.config.app.show_trails_in_ui) {
              const c0 = msg.contacts[0];
              state.trails.push({ x: c0.x, y: c0.y, ts: now });
              if (state.trails.length > 90) state.trails.shift();
              if (state.guided.active) {
                const edge = EDGES[state.guided.step];
                state.guided.samples[edge].push({ x: c0.x, y: c0.y });
              }
            }
            updateLiveReadouts();
          } else if (msg.type === "action") {
            const val = msg.value !== null && msg.value !== undefined ? `${msg.value}%` : msg.detail;
            state.lastActionText = `${msg.label} ${val || ""}`.trim();
            $("ro-action").textContent = state.lastActionText;
          } else if (msg.type === "key_captured") {
            state.config = msg.config;
            state.recordingKey = false;
            $("btn-record-key").textContent = "Record Key";
            $("btn-record-key").classList.remove("recording");
            renderAllMeta();
            renderControlsView();
            showToast(`Hold key set to ${msg.label}`);
          } else if (msg.type === "pause_key_captured") {
            state.config = msg.config;
            state.recordingPauseKey = false;
            $("btn-record-pause-key").textContent = "Record Shortcut";
            $("btn-record-pause-key").classList.remove("recording");
            renderAllMeta();
            renderControlsView();
            showToast(`Pause shortcut set to ${msg.label}`);
          } else if (msg.type === "config") {
            state.config = msg.config;
            renderAllMeta();
          } else if (msg.type === "close_prompt") {
            showCloseModal();
          }
        } catch (e) {
          console.error(e);
        }
      };
      ws.onclose = () => setTimeout(() => connectWS(port), 1200);
    } catch {
      setTimeout(() => connectWS(port), 1200);
    }
  }

  // ---------- Navigation ----------

  function bindNavigation() {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        const view = btn.dataset.view;
        state.view = view;
        document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
        if (view === "calibrate") syncCalibrationSliders();
        if (view === "controls") renderControlsView();
        if (view === "system") renderSystemView();
      });
    });

    $("master-toggle").addEventListener("click", async () => {
      const res = await api().toggle_enabled();
      state.config.enabled = res.enabled;
      renderAllMeta();
      showToast(res.enabled ? "Edge controls active" : "Edge controls paused");
    });
  }

  function renderAllMeta() {
    if (!state.config) return;
    const on = Boolean(state.config.enabled);
    const mt = $("master-toggle");
    mt.classList.toggle("on", on);
    $("master-toggle-label").textContent = on ? "Active" : "Paused";

    const hkLabel = state.config.hotkey?.label || "Left Ctrl";
    $("sidebar-keycap").textContent = hkLabel;
    if ($("hk-display")) $("hk-display").textContent = hkLabel;
    if ($("pause-hk-display")) $("pause-hk-display").textContent = state.config.pause_hotkey?.label || "Ctrl+Shift+P";
    if ($("opt-pause-hk-enabled")) $("opt-pause-hk-enabled").checked = Boolean(state.config.pause_hotkey?.enabled);

    $("device-chip").textContent = state.device.connected
      ? `${state.device.name} (${state.device.vendor_id}:${state.device.product_id})`
      : "No Precision Touchpad detected";
    $("dims-chip").textContent = `${state.device.physical_width_mm.toFixed(1)} × ${state.device.physical_height_mm.toFixed(1)} mm`;
    renderLiveLegend();
    syncCalibrationSliders();
  }

  function renderLiveLegend() {
    const el = $("live-legend");
    if (el && state.config) {
      const sw = state.config.calibration.strip_width;
      const activeEdge = state.frame.engine?.active_edge;
      el.innerHTML = EDGES.map((edge) => {
        const ec = state.config.edges[edge];
        const disabled = !ec.enabled || ec.action === "none";
        const mmSpan = edge === "top" || edge === "bottom"
          ? (state.device.physical_height_mm * sw[edge]).toFixed(1)
          : (state.device.physical_width_mm * sw[edge]).toFixed(1);
        return `
          <div class="legend-card ${disabled ? "disabled" : ""} ${activeEdge === edge ? "active" : ""}">
            <div class="lc-top">
              <span class="lc-edge">${EDGE_LABEL[edge]} Seam</span>
              <span class="lc-width">${mmSpan} mm</span>
            </div>
            <div class="lc-action">${disabled ? "Disabled" : actionLabel(ec.action)}</div>
          </div>
        `;
      }).join("");
    }

    const cel = $("live-corners-legend");
    if (cel && state.config?.corners) {
      const activeCorner = state.frame.engine?.active_corner;
      cel.innerHTML = CORNERS.map((corner) => {
        const cc = state.config.corners[corner] || { enabled: false, action: "none" };
        const disabled = !cc.enabled || cc.action === "none";
        return `
          <div class="corner-pill ${disabled ? "disabled" : ""} ${activeCorner === corner ? "active" : ""}">
            <span class="cp-label">${CORNER_SHORT[corner]}</span>
            <span class="cp-action">${disabled ? "Disabled" : shortButtonLabel(cc.action)}</span>
          </div>
        `;
      }).join("");
    }
  }

  function updateLiveReadouts() {
    $("hz-chip").textContent = `${Math.round(state.device.report_rate_hz || 0)} Hz`;
    const eng = state.frame.engine || {};
    const pill = $("live-state-pill");
    const txt = $("live-state-text");
    pill.classList.remove("armed", "active");

    if (!state.config?.enabled) {
      txt.textContent = "Paused";
    } else if (eng.active_corner) {
      pill.classList.add("active");
      txt.textContent = `Button · ${CORNER_LABEL[eng.active_corner]}`;
    } else if (eng.active_edge) {
      pill.classList.add("active");
      txt.textContent = `Active · ${EDGE_LABEL[eng.active_edge]} Edge`;
    } else if (eng.armed) {
      pill.classList.add("armed");
      txt.textContent = "Armed";
    } else {
      txt.textContent = "Ready";
    }

    if (state.frame.contacts?.length) {
      const c0 = state.frame.contacts[0];
      $("ro-coords").textContent = `${c0.x_mm.toFixed(1)} , ${c0.y_mm.toFixed(1)} mm`;
      if (eng.hover_zone === "edge" && eng.hover_edge) {
        $("ro-zone").textContent = `${EDGE_LABEL[eng.hover_edge]} Strip`;
      } else if (eng.hover_zone === "corner" && eng.hover_edge) {
        $("ro-zone").textContent = `${CORNER_LABEL[eng.hover_edge]} Button`;
      } else {
        $("ro-zone").textContent = "Center (Normal)";
      }
    } else {
      $("ro-coords").textContent = "— , — mm";
      $("ro-zone").textContent = "Idle";
    }

    document.querySelectorAll("#live-legend .legend-card").forEach((card, i) => {
      card.classList.toggle("active", eng.active_edge === EDGES[i]);
    });
    document.querySelectorAll("#live-corners-legend .corner-pill").forEach((pillEl, i) => {
      pillEl.classList.toggle("active", eng.active_corner === CORNERS[i]);
    });

    if (state.view === "system") {
      updateTelemetryTable();
    }
  }

  // ---------- 1:1 Trackpad Canvas Renderer ----------

  function getPadGeometry(canvas, wrapEl) {
    const dpr = window.devicePixelRatio || 1;
    const maxW = Math.min(540, Math.max(260, wrapEl.clientWidth - 4));
    const ratio = Math.max(1.1, Math.min(2.2, state.device.aspect_ratio || 1.5844));
    const padMargin = 22;
    const innerW = maxW - padMargin * 2;
    const innerH = Math.round(innerW / ratio);
    const totalW = Math.round(innerW + padMargin * 2);
    const totalH = Math.round(innerH + padMargin * 2);

    if (canvas.width !== Math.round(totalW * dpr) || canvas.height !== Math.round(totalH * dpr)) {
      canvas.width = Math.round(totalW * dpr);
      canvas.height = Math.round(totalH * dpr);
      canvas.style.width = `${totalW}px`;
      canvas.style.height = `${totalH}px`;
    }
    return { dpr, x: padMargin, y: padMargin, w: innerW, h: innerH, totalW, totalH };
  }

  function roundedRectPath(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function drawTrackpad(canvas, wrapEl, mode) {
    if (!canvas || !wrapEl || !state.config) return;
    const g = getPadGeometry(canvas, wrapEl);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(g.dpr, 0, 0, g.dpr, 0, 0);
    ctx.clearRect(0, 0, g.totalW, g.totalH);

    const cal = state.config.calibration;
    const bounds = cal.bounds;
    const sw = cal.strip_width;
    const dz = cal.corner_dead_zone;
    const eng = state.frame.engine || {};
    const isCal = mode === "calibrate";
    const guidedEdge = state.guided.active ? EDGES[state.guided.step] : null;

    // 1. Machined laptop body surround (physical seam frame)
    roundedRectPath(ctx, g.x - 10, g.y - 10, g.w + 20, g.h + 20, 18);
    ctx.fillStyle = "#0e1015";
    ctx.fill();
    ctx.lineWidth = 1;
    ctx.strokeStyle = eng.armed ? "rgba(96, 165, 250, 0.35)" : "rgba(255, 255, 255, 0.06)";
    ctx.stroke();

    // Physical recess groove shadow
    roundedRectPath(ctx, g.x - 2, g.y - 2, g.w + 4, g.h + 4, 13);
    ctx.fillStyle = "#050608";
    ctx.fill();

    // 2. Exact Trackpad Glass Surface
    ctx.save();
    roundedRectPath(ctx, g.x, g.y, g.w, g.h, 11);
    ctx.clip();

    const glassGrad = ctx.createLinearGradient(g.x, g.y, g.x, g.y + g.h);
    glassGrad.addColorStop(0, "#171a22");
    glassGrad.addColorStop(1, "#12151b");
    ctx.fillStyle = glassGrad;
    ctx.fillRect(g.x, g.y, g.w, g.h);

    // Subtle precision micro-grid inside glass (shows physical calibration feel)
    ctx.strokeStyle = "rgba(255, 255, 255, 0.025)";
    ctx.lineWidth = 1;
    const cols = 12;
    const rows = 8;
    for (let i = 1; i < cols; i++) {
      const gx = g.x + (g.w * i) / cols;
      ctx.beginPath(); ctx.moveTo(gx, g.y); ctx.lineTo(gx, g.y + g.h); ctx.stroke();
    }
    for (let j = 1; j < rows; j++) {
      const gy = g.y + (g.h * j) / rows;
      ctx.beginPath(); ctx.moveTo(g.x, gy); ctx.lineTo(g.x + g.w, gy); ctx.stroke();
    }

    // Calibrated usable rectangle
    const bx = g.x + bounds.min_x * g.w;
    const by = g.y + bounds.min_y * g.h;
    const bw = (bounds.max_x - bounds.min_x) * g.w;
    const bh = (bounds.max_y - bounds.min_y) * g.h;

    // Seamless corner boxes match EdgeControlEngine.classify_zone() exactly
    const tlW = Math.max(dz, sw.left) * bw;
    const tlH = Math.max(dz, sw.top) * bh;
    const trW = Math.max(dz, sw.right) * bw;
    const trH = Math.max(dz, sw.top) * bh;
    const blW = Math.max(dz, sw.left) * bw;
    const blH = Math.max(dz, sw.bottom) * bh;
    const brW = Math.max(dz, sw.right) * bw;
    const brH = Math.max(dz, sw.bottom) * bh;

    const cornerRects = {
      top_left:     { rx: bx, ry: by, rw: tlW, rh: tlH },
      top_right:    { rx: bx + bw - trW, ry: by, rw: trW, rh: trH },
      bottom_left:  { rx: bx, ry: by + bh - blH, rw: blW, rh: blH },
      bottom_right: { rx: bx + bw - brW, ry: by + bh - brH, rw: brW, rh: brH },
    };

    const stripRects = {
      top:    { rx: bx + tlW, ry: by, rw: Math.max(0, bw - tlW - trW), rh: bh * sw.top },
      bottom: { rx: bx + blW, ry: by + bh * (1 - sw.bottom), rw: Math.max(0, bw - blW - brW), rh: bh * sw.bottom },
      left:   { rx: bx, ry: by + tlH, rw: bw * sw.left, rh: Math.max(0, bh - tlH - blH) },
      right:  { rx: bx + bw * (1 - sw.right), ry: by + trH, rw: bw * sw.right, rh: Math.max(0, bh - trH - brH) },
    };

    // 3a. Draw the FOUR CORNER BUTTONS
    const cornersCfg = state.config.corners || {};
    for (const corner of CORNERS) {
      const r = cornerRects[corner];
      const cc = cornersCfg[corner] || { enabled: false, action: "none" };
      const enabled = cc.enabled && cc.action !== "none";
      const isActive = eng.active_corner === corner;
      const isHover = eng.hover_zone === "corner" && eng.hover_edge === corner;
      const isPulsing = eng.pulse_edge === corner && eng.pulse > 0;

      let fill = "rgba(255, 255, 255, 0.02)";
      let stroke = "rgba(255, 255, 255, 0.08)";
      if (isActive || isPulsing) {
        fill = `rgba(96, 165, 250, ${0.30 + (isPulsing ? eng.pulse * 0.24 : 0)})`;
        stroke = "rgba(96, 165, 250, 0.95)";
      } else if (eng.armed && enabled) {
        fill = isHover ? "rgba(96, 165, 250, 0.24)" : "rgba(96, 165, 250, 0.14)";
        stroke = "rgba(96, 165, 250, 0.55)";
      } else if (enabled) {
        fill = isHover ? "rgba(96, 165, 250, 0.16)" : "rgba(96, 165, 250, 0.065)";
        stroke = isHover ? "rgba(96, 165, 250, 0.48)" : "rgba(96, 165, 250, 0.22)";
      }

      ctx.fillStyle = fill;
      ctx.fillRect(r.rx, r.ry, r.rw, r.rh);
      ctx.strokeStyle = stroke;
      ctx.lineWidth = isActive || isPulsing ? 1.8 : 1;
      ctx.strokeRect(r.rx + 0.5, r.ry + 0.5, Math.max(0, r.rw - 1), Math.max(0, r.rh - 1));

      if (enabled && r.rw >= 34 && r.rh >= 24) {
        ctx.fillStyle = isActive || isPulsing ? "#dbeafe" : "rgba(191, 219, 254, 0.65)";
        ctx.font = "600 9.5px 'Segoe UI Variable Text', 'Segoe UI', sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(shortButtonLabel(cc.action), r.rx + r.rw / 2, r.ry + r.rh / 2);
      }
    }

    // 3b. Draw the FOUR EXTREME EDGE SLIDE STRIPS
    for (const edge of EDGES) {
      const r = stripRects[edge];
      const ec = state.config.edges[edge];
      const enabled = ec.enabled && ec.action !== "none";
      const isActive = eng.active_edge === edge;
      const isHover = eng.hover_edge === edge && eng.hover_zone === "edge";
      const isGuided = guidedEdge === edge;
      const isPulsing = eng.pulse_edge === edge && eng.pulse > 0;

      let fill = "rgba(255, 255, 255, 0.03)";
      let stroke = "rgba(255, 255, 255, 0.09)";

      if (isGuided) {
        fill = "rgba(96, 165, 250, 0.28)";
        stroke = "rgba(96, 165, 250, 0.9)";
      } else if (isActive) {
        fill = `rgba(52, 211, 153, ${0.26 + (isPulsing ? eng.pulse * 0.22 : 0)})`;
        stroke = "rgba(52, 211, 153, 0.95)";
      } else if (eng.armed && enabled) {
        fill = isHover ? "rgba(96, 165, 250, 0.24)" : "rgba(96, 165, 250, 0.13)";
        stroke = "rgba(96, 165, 250, 0.5)";
      } else if (enabled) {
        fill = isHover ? "rgba(52, 211, 153, 0.17)" : "rgba(52, 211, 153, 0.085)";
        stroke = isHover ? "rgba(52, 211, 153, 0.55)" : "rgba(52, 211, 153, 0.26)";
      }

      ctx.fillStyle = fill;
      ctx.fillRect(r.rx, r.ry, r.rw, r.rh);

      ctx.strokeStyle = stroke;
      ctx.lineWidth = isActive || isGuided || state.dragEdge === edge ? 2 : 1;
      ctx.beginPath();
      if (edge === "top") {
        ctx.moveTo(r.rx, r.ry + r.rh); ctx.lineTo(r.rx + r.rw, r.ry + r.rh);
      } else if (edge === "bottom") {
        ctx.moveTo(r.rx, r.ry); ctx.lineTo(r.rx + r.rw, r.ry);
      } else if (edge === "left") {
        ctx.moveTo(r.rx + r.rw, r.ry); ctx.lineTo(r.rx + r.rw, r.ry + r.rh);
      } else if (edge === "right") {
        ctx.moveTo(r.rx, r.ry); ctx.lineTo(r.rx, r.ry + r.rh);
      }
      ctx.stroke();

      if (isCal) {
        ctx.fillStyle = state.dragEdge === edge ? "#34d399" : "rgba(255, 255, 255, 0.42)";
        if (edge === "top" || edge === "bottom") {
          const hy = edge === "top" ? r.ry + r.rh : r.ry;
          roundedRectPath(ctx, r.rx + r.rw / 2 - 16, hy - 2, 32, 4, 2);
        } else {
          const hx = edge === "left" ? r.rx + r.rw : r.rx;
          roundedRectPath(ctx, hx - 2, r.ry + r.rh / 2 - 16, 4, 32, 2);
        }
        ctx.fill();
      }

      if (!isCal && enabled) {
        ctx.save();
        ctx.fillStyle = isActive ? "#d1fae5" : "rgba(243, 244, 246, 0.56)";
        ctx.font = "500 10.5px 'Segoe UI Variable Text', 'Segoe UI', sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        const lbl = actionLabel(ec.action)
          .replace(" Up / Down", "")
          .replace(" In / Out", "")
          .replace(" Back / Forward", "");
        if (edge === "top" || edge === "bottom") {
          ctx.fillText(lbl, r.rx + r.rw / 2, r.ry + r.rh / 2);
        } else {
          ctx.translate(r.rx + r.rw / 2, r.ry + r.rh / 2);
          ctx.rotate(edge === "left" ? -Math.PI / 2 : Math.PI / 2);
          ctx.fillText(lbl, 0, 0);
        }
        ctx.restore();
      }
    }

    // Center quiet hint
    if (!state.frame.contacts?.length && !state.guided.active) {
      ctx.fillStyle = "rgba(139, 146, 160, 0.28)";
      ctx.font = "500 11px 'Cascadia Mono', Consolas, monospace";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      const msg = isCal
        ? "TOUCH YOUR TRACKPAD TO TEST"
        : eng.armed
          ? "SLIDE EDGES OR TAP CORNERS"
          : "CENTER · NORMAL TRACKPAD";
      ctx.fillText(msg, g.x + g.w / 2, g.y + g.h / 2);
    }

    // 4. Calibration Trail (only visible during Calibrate view)
    const now = performance.now();
    state.trails = state.trails.filter((p) => now - p.ts < 1400);
    if (isCal && state.config.app.show_trails_in_ui && state.trails.length > 1) {
      for (let i = 1; i < state.trails.length; i++) {
        const p0 = state.trails[i - 1];
        const p1 = state.trails[i];
        const age = 1 - (now - p1.ts) / 1400;
        if (Math.hypot(p1.x - p0.x, p1.y - p0.y) > 0.2) continue;
        ctx.strokeStyle = `rgba(96, 165, 250, ${age * 0.55})`;
        ctx.lineWidth = 2.5;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(g.x + p0.x * g.w, g.y + p0.y * g.h);
        ctx.lineTo(g.x + p1.x * g.w, g.y + p1.y * g.h);
        ctx.stroke();
      }
    }

    // 5. Real-time Finger Contact Puck(s)
    for (const c of state.frame.contacts || []) {
      const px = g.x + c.x * g.w;
      const py = g.y + c.y * g.h;
      const onActiveControl = eng.active_edge !== null || eng.active_corner !== null;
      const color = eng.active_edge ? "#34d399" : eng.active_corner ? "#60a5fa" : eng.armed ? "#60a5fa" : "#f3f4f6";

      const rad = ctx.createRadialGradient(px, py, 2, px, py, 24);
      rad.addColorStop(0, onActiveControl ? (eng.active_edge ? "rgba(52, 211, 153, 0.48)" : "rgba(96, 165, 250, 0.52)") : eng.armed ? "rgba(96, 165, 250, 0.4)" : "rgba(255, 255, 255, 0.22)");
      rad.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = rad;
      ctx.beginPath();
      ctx.arc(px, py, 24, 0, Math.PI * 2);
      ctx.fill();

      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(px, py, 10, 0, Math.PI * 2);
      ctx.stroke();

      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(px, py, 3.8, 0, Math.PI * 2);
      ctx.fill();
    }

    ctx.restore();

    // 6. Outer glass border + clickpad flash
    roundedRectPath(ctx, g.x, g.y, g.w, g.h, 11);
    ctx.lineWidth = state.frame.button_down ? 2 : 1;
    ctx.strokeStyle = state.frame.button_down
      ? "rgba(52, 211, 153, 0.65)"
      : "rgba(255, 255, 255, 0.14)";
    ctx.stroke();

    // 7. Tiny edge seam markers on the outer bezel frame
    const seamColor = eng.armed ? "rgba(96, 165, 250, 0.7)" : "rgba(52, 211, 153, 0.4)";
    ctx.strokeStyle = seamColor;
    ctx.lineWidth = 2;
    ctx.lineCap = "round";
    ctx.beginPath(); ctx.moveTo(bx + tlW, g.y - 6); ctx.lineTo(bx + bw - trW, g.y - 6); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(bx + blW, g.y + g.h + 6); ctx.lineTo(bx + bw - brW, g.y + g.h + 6); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(g.x - 6, by + tlH); ctx.lineTo(g.x - 6, by + bh - blH); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(g.x + g.w + 6, by + trH); ctx.lineTo(g.x + g.w + 6, by + bh - brH); ctx.stroke();
  }

  function renderLoop() {
    if (state.view === "live") {
      drawTrackpad($("live-canvas"), $("live-pad-wrap"), "live");
    } else if (state.view === "calibrate") {
      drawTrackpad($("cal-canvas"), $("cal-pad-wrap"), "calibrate");
    }
    requestAnimationFrame(renderLoop);
  }

  // ---------- Calibration View ----------

  function bindCalibrationUI() {
    for (const edge of EDGES) {
      const sl = $(`sl-strip-${edge}`);
      sl.addEventListener("input", () => {
        const val = parseFloat(sl.value) / 100;
        $(`val-strip-${edge}`).textContent = `${parseFloat(sl.value).toFixed(1).replace(/\.0$/, "")}%`;
        queueConfigPatch({ calibration: { strip_width: { [edge]: val } } });
      });
    }

    $("sl-corner-dz").addEventListener("input", (e) => {
      const v = parseFloat(e.target.value) / 100;
      $("val-corner-dz").textContent = `${e.target.value}%`;
      queueConfigPatch({ calibration: { corner_dead_zone: v } });
    });

    $("btn-reset-cal").addEventListener("click", () => {
      queueConfigPatch({
        calibration: {
          bounds: { min_x: 0, max_x: 1, min_y: 0, max_y: 1 },
          strip_width: { top: 0.14, bottom: 0.14, left: 0.11, right: 0.11 },
          corner_dead_zone: 0.16,
        },
      }, true);
      showToast("Calibration reset to defaults");
    });

    // Direct drag handles on the exact 1:1 trackpad canvas
    const canvas = $("cal-canvas");
    const wrap = $("cal-pad-wrap");

    function hitTestEdge(clientX, clientY) {
      const rect = canvas.getBoundingClientRect();
      const g = getPadGeometry(canvas, wrap);
      const px = clientX - rect.left;
      const py = clientY - rect.top;
      const cal = state.config.calibration;
      const b = cal.bounds;
      const sw = cal.strip_width;
      const bx = g.x + b.min_x * g.w;
      const by = g.y + b.min_y * g.h;
      const bw = (b.max_x - b.min_x) * g.w;
      const bh = (b.max_y - b.min_y) * g.h;

      const tol = 10;
      if (Math.abs(py - (by + bh * sw.top)) <= tol && px >= bx && px <= bx + bw) return "top";
      if (Math.abs(py - (by + bh * (1 - sw.bottom))) <= tol && px >= bx && px <= bx + bw) return "bottom";
      if (Math.abs(px - (bx + bw * sw.left)) <= tol && py >= by && py <= by + bh) return "left";
      if (Math.abs(px - (bx + bw * (1 - sw.right))) <= tol && py >= by && py <= by + bh) return "right";
      return null;
    }

    canvas.addEventListener("pointerdown", (e) => {
      const edge = hitTestEdge(e.clientX, e.clientY);
      if (!edge) return;
      state.dragEdge = edge;
      canvas.setPointerCapture(e.pointerId);
    });

    canvas.addEventListener("pointermove", (e) => {
      if (!state.dragEdge) {
        const hit = hitTestEdge(e.clientX, e.clientY);
        canvas.style.cursor = hit === "top" || hit === "bottom" ? "ns-resize" : hit === "left" || hit === "right" ? "ew-resize" : "default";
        return;
      }
      const rect = canvas.getBoundingClientRect();
      const g = getPadGeometry(canvas, wrap);
      const b = state.config.calibration.bounds;
      const bx = g.x + b.min_x * g.w;
      const by = g.y + b.min_y * g.h;
      const bw = (b.max_x - b.min_x) * g.w;
      const bh = (b.max_y - b.min_y) * g.h;
      const px = e.clientX - rect.left;
      const py = e.clientY - rect.top;

      let pct = 0.12;
      if (state.dragEdge === "top") pct = (py - by) / bh;
      else if (state.dragEdge === "bottom") pct = (by + bh - py) / bh;
      else if (state.dragEdge === "left") pct = (px - bx) / bw;
      else if (state.dragEdge === "right") pct = (bx + bw - px) / bw;

      pct = Math.max(0.04, Math.min(0.28, Math.round(pct * 200) / 200));
      queueConfigPatch({ calibration: { strip_width: { [state.dragEdge]: pct } } });
      syncCalibrationSliders();
    });

    canvas.addEventListener("pointerup", () => {
      state.dragEdge = null;
    });

    // Guided Seam Calibration
    $("btn-guided-cal").addEventListener("click", startGuidedCalibration);
    $("btn-guided-cancel").addEventListener("click", () => {
      state.guided.active = false;
      $("guided-banner").classList.add("hidden");
    });
    $("btn-guided-next").addEventListener("click", advanceGuidedCalibration);
  }

  function syncCalibrationSliders() {
    if (!state.config) return;
    const cal = state.config.calibration;
    for (const edge of EDGES) {
      const pct = +(cal.strip_width[edge] * 100).toFixed(1);
      const sl = $(`sl-strip-${edge}`);
      const lbl = $(`val-strip-${edge}`);
      if (sl) sl.value = pct;
      if (lbl) lbl.textContent = `${pct}%`;
    }
    const dz = Math.round(cal.corner_dead_zone * 100);
    $("sl-corner-dz").value = dz;
    $("val-corner-dz").textContent = `${dz}%`;

    const b = cal.bounds;
    $("bounds-readout").textContent =
      `Active bounds: X [${(b.min_x * 100).toFixed(1)}%, ${(b.max_x * 100).toFixed(1)}%] · Y [${(b.min_y * 100).toFixed(1)}%, ${(b.max_y * 100).toFixed(1)}%]`;
  }

  const GUIDED_COPY = [
    ["TOP", "Rest your finger flush against the top laptop seam and slide left to right."],
    ["BOTTOM", "Rest your finger flush against the bottom seam and slide left to right."],
    ["LEFT", "Rest your finger flush against the left seam and slide top to bottom."],
    ["RIGHT", "Rest your finger flush against the right seam and slide top to bottom."],
  ];

  function startGuidedCalibration() {
    state.guided = { active: true, step: 0, samples: { top: [], bottom: [], left: [], right: [] } };
    state.trails = [];
    $("guided-banner").classList.remove("hidden");
    updateGuidedBanner();
  }

  function updateGuidedBanner() {
    const idx = state.guided.step;
    $("guided-step-badge").textContent = `${idx + 1} / 4`;
    $("guided-title").textContent = `Slide along the ${GUIDED_COPY[idx][0]} physical seam`;
    $("guided-sub").textContent = GUIDED_COPY[idx][1];
    $("btn-guided-next").textContent = idx === 3 ? "Finish & Save" : "Next Edge";
  }

  function advanceGuidedCalibration() {
    if (state.guided.step < 3) {
      state.guided.step += 1;
      state.trails = [];
      updateGuidedBanner();
      return;
    }
    // Compute real calibrated sensor bounds from collected edge samples
    const s = state.guided.samples;
    const median = (arr) => {
      if (!arr.length) return null;
      const sorted = [...arr].sort((a, b) => a - b);
      return sorted[Math.floor(sorted.length / 2)];
    };
    const topY = median(s.top.map((p) => p.y));
    const botY = median(s.bottom.map((p) => p.y));
    const leftX = median(s.left.map((p) => p.x));
    const rightX = median(s.right.map((p) => p.x));

    const newBounds = {
      min_x: leftX !== null ? Math.max(0, Math.min(0.22, leftX - 0.02)) : 0,
      max_x: rightX !== null ? Math.min(1, Math.max(0.78, rightX + 0.02)) : 1,
      min_y: topY !== null ? Math.max(0, Math.min(0.22, topY - 0.02)) : 0,
      max_y: botY !== null ? Math.min(1, Math.max(0.78, botY + 0.02)) : 1,
    };

    state.guided.active = false;
    $("guided-banner").classList.add("hidden");
    queueConfigPatch({ calibration: { bounds: newBounds } }, true);
    showToast("Physical seam calibration saved");
  }

  // ---------- Controls & Hotkeys View ----------

  function bindControlsUI() {
    $("btn-record-key").addEventListener("click", async () => {
      if (state.recordingKey) {
        state.recordingKey = false;
        await api().cancel_key_capture();
        $("btn-record-key").textContent = "Record Key";
        $("btn-record-key").classList.remove("recording");
        return;
      }
      state.recordingKey = true;
      $("btn-record-key").textContent = "Press any key…";
      $("btn-record-key").classList.add("recording");
      await api().start_key_capture();
    });

    $("opt-suppress-key").addEventListener("change", (e) => {
      queueConfigPatch({ hotkey: { suppress_key: e.target.checked } }, true);
    });
    $("opt-suppress-cursor-mode").addEventListener("change", (e) => {
      queueConfigPatch({ hotkey: { suppress_cursor_mode: e.target.checked ? "while_held" : "on_edge" } }, true);
    });
    $("opt-allow-ext-mouse").addEventListener("change", (e) => {
      queueConfigPatch({ hotkey: { allow_external_mouse: e.target.checked } }, true);
    });

    $("opt-pause-hk-enabled").addEventListener("change", (e) => {
      queueConfigPatch({ pause_hotkey: { enabled: e.target.checked } }, true);
      showToast(e.target.checked ? "Pause/resume shortcut enabled" : "Pause/resume shortcut disabled");
    });

    $("btn-record-pause-key").addEventListener("click", async () => {
      if (state.recordingPauseKey) {
        state.recordingPauseKey = false;
        await api().cancel_pause_key_capture();
        $("btn-record-pause-key").textContent = "Record Shortcut";
        $("btn-record-pause-key").classList.remove("recording");
        return;
      }
      state.recordingPauseKey = true;
      $("btn-record-pause-key").textContent = "Press shortcut…";
      $("btn-record-pause-key").classList.add("recording");
      await api().start_pause_key_capture();
    });
  }

  function renderControlsView() {
    if (!state.boot || !state.config) return;
    const hk = state.config.hotkey;
    const phk = state.config.pause_hotkey || { enabled: false, label: "Ctrl+Shift+P" };
    $("hk-display").textContent = hk.label;
    $("opt-suppress-key").checked = Boolean(hk.suppress_key);
    $("opt-suppress-cursor-mode").checked = hk.suppress_cursor_mode === "while_held";
    $("opt-allow-ext-mouse").checked = Boolean(hk.allow_external_mouse);
    $("pause-hk-display").textContent = phk.label || "Ctrl+Shift+P";
    $("opt-pause-hk-enabled").checked = Boolean(phk.enabled);

    // Quick Hold Key pills
    $("hk-presets").innerHTML = state.boot.hotkey_presets
      .map((p) => `<button class="chip-btn ${hk.vk === p.vk ? "active" : ""}" data-vk="${p.vk}" data-label="${p.label}" title="${p.note}">${p.label}</button>`)
      .join("");
    document.querySelectorAll("#hk-presets .chip-btn").forEach((b) => {
      b.addEventListener("click", () => {
        const vk = parseInt(b.dataset.vk, 10);
        const label = b.dataset.label;
        queueConfigPatch({ hotkey: { vk, label } }, true);
        renderAllMeta();
        renderControlsView();
        showToast(`Hold key set to ${label}`);
      });
    });

    // Edge Presets
    $("preset-pills").innerHTML = Object.entries(state.boot.presets)
      .map(([id, p]) => `<button class="chip-btn" data-preset="${id}" title="${p.description}">${p.label}</button>`)
      .join("");
    document.querySelectorAll("#preset-pills .chip-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        const updated = await api().apply_preset(b.dataset.preset);
        state.config = updated;
        renderAllMeta();
        renderControlsView();
        showToast(`Preset applied: ${b.textContent}`);
      });
    });

    // 4 Edge Slide Cards
    const actionsOpts = state.boot.actions
      .map((a) => `<option value="${a.id}">${a.label}</option>`)
      .join("");

    $("edges-grid").innerHTML = EDGES.map((edge) => {
      const ec = state.config.edges[edge];
      return `
        <div class="edge-card ${ec.enabled ? "" : "disabled"}" id="card-${edge}">
          <div class="edge-card-head">
            <div class="edge-name">
              <span class="edge-indicator ${edge}"></span>
              <span>${EDGE_LABEL[edge]} Edge</span>
            </div>
            <input type="checkbox" class="toggle" data-edge="${edge}" data-field="enabled" ${ec.enabled ? "checked" : ""} />
          </div>

          <div class="field-row">
            <span class="field-label">Slide Action</span>
            <select data-edge="${edge}" data-field="action">${actionsOpts}</select>
          </div>

          <div class="edge-slider-row">
            <span class="field-label">Sensitivity</span>
            <input type="range" min="0.2" max="3.0" step="0.1" value="${ec.sensitivity}" data-edge="${edge}" data-field="sensitivity" />
            <span class="mono val" id="sens-val-${edge}">${ec.sensitivity.toFixed(1)}×</span>
          </div>

          <label class="switch-row">
            <span>Invert direction</span>
            <input type="checkbox" class="toggle" data-edge="${edge}" data-field="invert" ${ec.invert ? "checked" : ""} />
          </label>
        </div>
      `;
    }).join("");

    for (const edge of EDGES) {
      const ec = state.config.edges[edge];
      const actSel = document.querySelector(`select[data-edge="${edge}"][data-field="action"]`);
      if (actSel) actSel.value = ec.action;
    }

    document.querySelectorAll("#edges-grid [data-edge]").forEach((el) => {
      const edge = el.dataset.edge;
      const field = el.dataset.field;
      const evtName = el.type === "range" ? "input" : "change";
      el.addEventListener(evtName, () => {
        let val;
        if (el.type === "checkbox") val = el.checked;
        else if (el.type === "range") val = parseFloat(el.value);
        else val = el.value;

        queueConfigPatch({ edges: { [edge]: { [field]: val } } }, el.type !== "range");
        if (field === "enabled") $(`card-${edge}`).classList.toggle("disabled", !val);
        if (field === "sensitivity") $(`sens-val-${edge}`).textContent = `${val.toFixed(1)}×`;
        renderLiveLegend();
      });
    });

    // 4 Corner Button Cards
    const btnOpts = (state.boot.button_actions || [])
      .map((a) => `<option value="${a.id}">${a.label}</option>`)
      .join("");

    $("corners-grid").innerHTML = CORNERS.map((corner) => {
      const cc = (state.config.corners && state.config.corners[corner]) || { enabled: true, action: "none" };
      return `
        <div class="corner-card ${cc.enabled ? "" : "disabled"}" id="ccard-${corner}">
          <div class="edge-card-head">
            <div class="edge-name">
              <span class="corner-indicator ${corner}"></span>
              <span>${CORNER_LABEL[corner]} Corner</span>
            </div>
            <input type="checkbox" class="toggle" data-corner="${corner}" data-field="enabled" ${cc.enabled ? "checked" : ""} />
          </div>
          <div class="field-row">
            <span class="field-label">Button Action</span>
            <select data-corner="${corner}" data-field="action">${btnOpts}</select>
          </div>
        </div>
      `;
    }).join("");

    for (const corner of CORNERS) {
      const cc = (state.config.corners && state.config.corners[corner]) || { enabled: true, action: "none" };
      const sel = document.querySelector(`select[data-corner="${corner}"][data-field="action"]`);
      if (sel) sel.value = cc.action;
    }

    document.querySelectorAll("#corners-grid [data-corner]").forEach((el) => {
      const corner = el.dataset.corner;
      const field = el.dataset.field;
      el.addEventListener("change", () => {
        const val = el.type === "checkbox" ? el.checked : el.value;
        queueConfigPatch({ corners: { [corner]: { [field]: val } } }, true);
        if (field === "enabled") $(`ccard-${corner}`).classList.toggle("disabled", !val);
        renderLiveLegend();
      });
    });
  }

  // ---------- Settings View ----------

  function bindSystemUI() {
    $("sys-startup").addEventListener("change", async (e) => {
      const res = await api().set_startup(e.target.checked);
      state.config = res.config;
      e.target.checked = res.enabled;
      showToast(res.enabled ? "Added to Windows Startup" : "Removed from Windows Startup");
    });

    $("sys-minimized").addEventListener("change", async (e) => {
      queueConfigPatch({ app: { start_minimized: e.target.checked } }, true);
      if (state.config.app.launch_on_startup) {
        await api().set_startup(true); // refresh startup command flag
      }
    });

    $("sys-close-action").addEventListener("change", (e) => {
      queueConfigPatch({ app: { close_action: e.target.value } }, true);
      const label = { ask: "Always ask", tray: "Keep in background", quit: "Close fully" }[e.target.value] || e.target.value;
      showToast(`Close behavior: ${label}`);
    });

    $("sys-osd").addEventListener("change", (e) => {
      queueConfigPatch({ app: { show_osd: e.target.checked } }, true);
    });

    $("sys-trails").addEventListener("change", (e) => {
      queueConfigPatch({ app: { show_trails_in_ui: e.target.checked } }, true);
    });

    $("btn-open-config").addEventListener("click", () => api().open_config_folder());

    $("btn-reset-all").addEventListener("click", async () => {
      const updated = await api().reset_config();
      state.config = updated;
      renderAllMeta();
      renderControlsView();
      renderSystemView();
      showToast("All settings reset to defaults");
    });

    $("btn-quit").addEventListener("click", () => api().quit_app());
  }

  function renderSystemView() {
    if (!state.config) return;
    const a = state.config.app;
    $("sys-startup").checked = Boolean(a.launch_on_startup);
    $("sys-minimized").checked = Boolean(a.start_minimized);
    $("sys-close-action").value = a.close_action || "ask";
    $("sys-osd").checked = Boolean(a.show_osd);
    $("sys-trails").checked = Boolean(a.show_trails_in_ui);
    updateTelemetryTable();
  }

  function updateTelemetryTable() {
    const d = state.device;
    const el = $("telemetry-table");
    if (!el) return;
    const rows = [
      ["Device", d.connected ? d.name : "Not detected"],
      ["Hardware ID", d.connected ? `${d.vendor_id}:${d.product_id}` : "—"],
      ["Physical Size", `${d.physical_width_mm.toFixed(1)} × ${d.physical_height_mm.toFixed(1)} mm`],
      ["Aspect Ratio", d.aspect_ratio.toFixed(3)],
      ["Logical Resolution", `${d.logical_max_x} × ${d.logical_max_y}`],
      ["Live Report Rate", `${Math.round(d.report_rate_hz || 0)} Hz`],
      ["Active Contacts", `${state.frame.contacts?.length || 0}`],
      ["Config File", "config.json"],
    ];
    el.innerHTML = rows
      .map(([k, v]) => `<div class="tel-row"><span class="tel-k">${k}</span><span class="tel-v">${v}</span></div>`)
      .join("");
  }

  const REPO_URL = "https://github.com/mehsher/qdek";
  const WORKS_AUTO_REDIRECT_MS = 3000;
  let worksAutoTimer = null;

  function syncWorksButtons() {
    document.querySelectorAll(".btn-works").forEach((btn) => {
      btn.classList.toggle("stage-star", state.worksStageStar);
      btn.setAttribute("aria-label", state.worksStageStar ? "Star on GitHub" : "It works for me");
    });
  }

  function resetWorksStage() {
    if (worksAutoTimer !== null) {
      clearTimeout(worksAutoTimer);
      worksAutoTimer = null;
    }
    if (!state.worksStageStar) return;
    state.worksStageStar = false;
    syncWorksButtons();
  }

  async function triggerWorksRedirect() {
    resetWorksStage();
    await api().open_url(REPO_URL);
  }

  async function handleWorksClick(e) {
    e.stopPropagation();
    if (state.worksStageStar) {
      await triggerWorksRedirect();
      return;
    }
    state.worksStageStar = true;
    syncWorksButtons();
    worksAutoTimer = setTimeout(() => {
      if (state.worksStageStar) {
        triggerWorksRedirect();
      }
    }, WORKS_AUTO_REDIRECT_MS);
  }

  async function handleBugClick(e) {
    e.stopPropagation();
    resetWorksStage();
    await api().submit_feedback("bug");
    showToast("Details copied, paste them in the GitHub form");
  }

  function bindAboutUI() {
    try { localStorage.removeItem("qdek_works_confirmed"); } catch {}
    syncWorksButtons();

    const link = $("about-github-link");
    if (link) {
      link.addEventListener("click", (e) => {
        e.preventDefault();
        resetWorksStage();
        api().open_url(REPO_URL);
      });
    }
    const worksBtn = $("btn-feedback-works");
    if (worksBtn) worksBtn.addEventListener("click", handleWorksClick);
    const closeWorksBtn = $("btn-close-works");
    if (closeWorksBtn) closeWorksBtn.addEventListener("click", handleWorksClick);
    const bugBtn = $("btn-feedback-bug");
    if (bugBtn) bugBtn.addEventListener("click", handleBugClick);
    const closeBugBtn = $("btn-close-bug");
    if (closeBugBtn) closeBugBtn.addEventListener("click", handleBugClick);

    // Reset Stage 2 back to Stage 1 on any other action (click anywhere, keydown, nav)
    document.addEventListener("click", (e) => {
      if (state.worksStageStar && !e.target.closest(".btn-works")) {
        resetWorksStage();
      }
    }, true);
    document.addEventListener("keydown", () => {
      if (state.worksStageStar) resetWorksStage();
    }, true);
  }

  function showCloseModal() {
    resetWorksStage();
    const never = $("close-never-ask");
    if (never) never.checked = false;
    const modal = $("close-modal");
    if (modal) modal.classList.remove("hidden");
  }

  function hideCloseModal() {
    const modal = $("close-modal");
    if (modal) modal.classList.add("hidden");
    resetWorksStage();
  }

  function bindCloseModal() {
    const modal = $("close-modal");
    if (!modal) return;
    $("btn-close-cancel").addEventListener("click", hideCloseModal);
    $("btn-close-bg").addEventListener("click", async () => {
      const never = Boolean($("close-never-ask")?.checked);
      hideCloseModal();
      if (never) {
        await flushConfigPatch({ app: { close_action: "tray" } });
      }
      api().hide_to_tray();
    });
    $("btn-close-quit").addEventListener("click", async () => {
      const never = Boolean($("close-never-ask")?.checked);
      hideCloseModal();
      if (never) {
        await flushConfigPatch({ app: { close_action: "quit" } });
      }
      api().quit_app();
    });
    modal.addEventListener("click", (e) => {
      if (e.target === modal) hideCloseModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !modal.classList.contains("hidden")) {
        hideCloseModal();
      }
    });
  }

  window.addEventListener("DOMContentLoaded", init);
})();
