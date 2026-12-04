/* 视野 · WebCam Monitor — dashboard logic */
(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const enc = encodeURIComponent;

  const state = {
    device: localStorage.getItem("monitor.device") || "",
    devices: [],
    status: null,
    recording: null,
    motionEnabled: false,
    prevMotion: false,
    sound: localStorage.getItem("monitor.sound") === "1",
    retryTimer: null,
    pollTicks: 0,
    busy: false,
  };

  // ---------------------------------------------------------------- utils
  function fmtDuration(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
  }

  function fmtTime(ts) {
    if (!ts) return "--:--:--";
    return new Date(ts * 1000).toLocaleTimeString("zh-CN", { hour12: false });
  }

  function fmtDate(ts) {
    if (!ts) return "";
    const d = new Date(ts * 1000);
    return `${d.getMonth() + 1}月${d.getDate()}日 ${d.toLocaleTimeString("zh-CN", { hour12: false })}`;
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  async function api(path, options = {}) {
    const response = await fetch(path, options);
    if (response.status === 401) {
      window.location.href = "/login";
      throw new Error("登录状态已失效");
    }
    if (!response.ok) {
      let detail = `请求失败（${response.status}）`;
      try {
        const body = await response.json();
        if (body && body.detail) detail = body.detail;
      } catch (_) {
        /* ignore non-JSON errors */
      }
      throw new Error(detail);
    }
    return response.json().catch(() => ({}));
  }

  let toastTimer = null;
  function toast(message, isError = false) {
    const el = $("#toast");
    el.textContent = message;
    el.classList.toggle("error", Boolean(isError));
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  let audioContext = null;
  function beep() {
    if (!state.sound) return;
    try {
      audioContext = audioContext || new (window.AudioContext || window.webkitAudioContext)();
      const osc = audioContext.createOscillator();
      const gain = audioContext.createGain();
      osc.type = "sine";
      osc.frequency.value = 880;
      gain.gain.setValueAtTime(0.09, audioContext.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.0001, audioContext.currentTime + 0.25);
      osc.connect(gain).connect(audioContext.destination);
      osc.start();
      osc.stop(audioContext.currentTime + 0.26);
    } catch (_) {
      /* audio is optional */
    }
  }

  // ---------------------------------------------------------------- video
  function showPlaceholder(title, subtitle) {
    $("#placeholder-text").textContent = title;
    $("#placeholder-sub").textContent = subtitle || "";
    $("#placeholder").classList.remove("hidden");
  }

  function hidePlaceholder() {
    $("#placeholder").classList.add("hidden");
  }

  function setConn(mode) {
    const pill = $("#conn-pill");
    pill.className = "pill";
    const dot = '<i class="dot"></i>';
    if (mode === "online") {
      pill.classList.add("pill-ok");
      pill.innerHTML = `${dot}在线`;
    } else if (mode === "offline") {
      pill.classList.add("pill-danger");
      pill.innerHTML = `${dot}离线`;
    } else {
      pill.classList.add("pill-warn");
      pill.innerHTML = `${dot}等待画面`;
    }
  }

  function startStream() {
    clearTimeout(state.retryTimer);
    const img = $("#stream");
    if (!state.device) {
      img.removeAttribute("src");
      return;
    }
    showPlaceholder("正在连接摄像头…", "首次启动可能需要几秒钟");
    img.onload = () => {
      hidePlaceholder();
      setConn("online");
    };
    img.onerror = () => {
      setConn("offline");
      showPlaceholder("画面连接中断", "3 秒后自动重试，请确认摄像头未被其他程序占用");
      state.retryTimer = setTimeout(startStream, 3000);
    };
    img.src = `/api/stream?device=${enc(state.device)}&t=${Date.now()}`;
  }

  // ---------------------------------------------------------------- devices
  async function loadDevices() {
    try {
      const data = await api("/api/devices");
      state.devices = data.devices || [];
      const select = $("#device-select");
      select.innerHTML = "";

      if (!state.devices.length) {
        select.innerHTML = '<option value="">未检测到摄像头</option>';
        $("#stream").removeAttribute("src");
        showPlaceholder(
          "未检测到摄像头",
          "请检查设备连接；Windows 需在「隐私和安全性 → 摄像头」中允许桌面应用访问，Linux 可检查 /dev/video* 与 video 用户组"
        );
        setConn("offline");
        return;
      }

      for (const device of state.devices) {
        const option = document.createElement("option");
        option.value = device.id;
        option.textContent = device.available ? device.name : `${device.name}（不可用）`;
        option.disabled = !device.available;
        select.appendChild(option);
      }

      const current = state.devices.find((device) => device.id === state.device);
      if (!current || !current.available) {
        const preferred = state.devices.find((device) => device.available) || state.devices[0];
        state.device = preferred.id;
        localStorage.setItem("monitor.device", state.device);
      }
      select.value = state.device;

      const device = state.devices.find((item) => item.id === state.device);
      $("#device-name").textContent = device ? device.name : "摄像头";
      startStream();
      await pollStatus();
    } catch (error) {
      setConn("offline");
      toast(`读取摄像头列表失败：${error.message}`, true);
    }
  }

  async function refreshDevices() {
    const button = $("#refresh-devices");
    if (button.disabled) return;
    button.disabled = true;
    button.textContent = "扫描中…";
    try {
      const data = await api("/api/devices/refresh", { method: "POST" });
      state.devices = data.devices || [];
      toast(`扫描完成，发现 ${state.devices.filter((device) => device.available).length} 个可用摄像头`);
      await loadDevices();
    } catch (error) {
      toast(`扫描失败：${error.message}`, true);
    } finally {
      button.disabled = false;
      button.textContent = "↻ 扫描";
    }
  }

  // ---------------------------------------------------------------- status
  function updateMotionUi(motionActive) {
    const pill = $("#motion-pill");
    pill.className = "pill";
    if (!state.motionEnabled) {
      pill.textContent = "移动侦测 关";
      $("#btn-motion").classList.remove("on");
      return;
    }
    pill.classList.add("motion-pill-on");
    pill.textContent = motionActive ? "检测到移动" : "移动侦测 开";
    if (motionActive) pill.classList.add("motion-alert");
    $("#btn-motion").classList.add("on");
  }

  function renderRecording(recording) {
    const indicator = $("#rec-indicator");
    const button = $("#btn-record");
    if (recording) {
      indicator.classList.remove("hidden");
      $("#rec-time").textContent = fmtDuration(recording.seconds);
      button.classList.add("recording");
      button.innerHTML = '<span class="ico rec-ico">■</span>停止录像';
    } else {
      indicator.classList.add("hidden");
      button.classList.remove("recording");
      button.innerHTML = '<span class="ico rec-ico">●</span>开始录像';
    }
  }

  async function pollStatus() {
    try {
      const data = await api("/api/status");
      state.status = data;
      const active = (data.active || {})[state.device];
      const device = (data.devices || []).find((item) => item.id === state.device);

      if (device) {
        $("#device-name").textContent = device.name;
        $("#stat-backend").textContent = device.backend || "-";
      }

      if (active) {
        const width = active.width || 0;
        const height = active.height || 0;
        const resolution = width ? `${width}×${height}` : "-";
        $("#stat-res").textContent = resolution;
        $("#res-badge").textContent = resolution;
        $("#stat-fps").textContent = active.fps ? `${Number(active.fps).toFixed(1)} FPS` : "-";
        $("#fps-badge").textContent = `${Math.round(Number(active.fps) || 0)} FPS`;

        const motionActive = Boolean(active.motion);
        state.motionEnabled = Boolean(active.motionEnabled);
        updateMotionUi(motionActive);
        if (motionActive && !state.prevMotion) beep();
        state.prevMotion = motionActive;

        state.recording = active.recording || null;
        renderRecording(state.recording);

        if (active.lastError && !active.fps) {
          setConn("offline");
          showPlaceholder("摄像头异常", active.lastError);
        } else if (active.running && active.fps > 0) {
          hidePlaceholder();
          setConn("online");
        } else {
          setConn("warn");
        }
      } else {
        setConn("warn");
        $("#stat-res").textContent = "-";
        $("#stat-fps").textContent = "-";
        $("#stat-backend").textContent = device ? device.backend : "-";
        $("#fps-badge").textContent = "0 FPS";
      }

      if (data.uptime != null) {
        const uptime = fmtDuration(data.uptime);
        $("#server-uptime").textContent = `运行 ${uptime}`;
        $("#stat-uptime").textContent = uptime;
      }
      if (data.storage) {
        $("#storage-line").textContent = `磁盘可用 ${data.storage.freeText} / 共 ${data.storage.totalText}`;
      }

      state.pollTicks += 1;
      if (state.pollTicks % 3 === 0) {
        await loadEvents();
        if (state.pollTicks % 9 === 0) {
          await loadSnapshots();
          await loadRecordings();
        }
      }
    } catch (_) {
      setConn("offline");
    }
  }

  // ---------------------------------------------------------------- motion events
  async function loadEvents() {
    try {
      const data = await api("/api/events?limit=30");
      const items = data.items || [];
      const list = $("#event-list");
      if (!items.length) {
        list.innerHTML = '<li class="empty">暂无事件</li>';
        return;
      }
      list.innerHTML = items
        .map(
          (item) => `
        <li class="event-item">
          <a href="${escapeHtml(item.url)}" target="_blank" rel="noopener">
            <img src="${escapeHtml(item.url)}" alt="移动事件截图" loading="lazy">
          </a>
          <div class="event-meta">
            <b>${escapeHtml(item.deviceName || item.deviceId)}</b>
            <span>${fmtDate(item.time)} · 占比 ${(Number(item.score) * 100).toFixed(1)}%</span>
          </div>
        </li>`
        )
        .join("");
    } catch (_) {
      /* keep previous events */
    }
  }

  async function clearEvents() {
    try {
      await api("/api/events", { method: "DELETE" });
      await loadEvents();
      toast("移动事件已清空");
    } catch (error) {
      toast(`清空失败：${error.message}`, true);
    }
  }

  // ---------------------------------------------------------------- gallery
  async function loadSnapshots() {
    try {
      const data = await api("/api/snapshots");
      const items = data.items || [];
      $("#snap-count").textContent = String(items.length);
      const grid = $("#snap-grid");
      if (!items.length) {
        grid.innerHTML = '<p class="empty">暂无截图</p>';
        return;
      }
      grid.innerHTML = items
        .map(
          (item) => `
        <figure class="thumb">
          <a href="${escapeHtml(item.url)}" target="_blank" rel="noopener">
            <img src="${escapeHtml(item.url)}" alt="截图 ${escapeHtml(item.name)}" loading="lazy">
          </a>
          <button class="del" type="button" data-name="${escapeHtml(item.name)}" title="删除">✕</button>
        </figure>`
        )
        .join("");
    } catch (_) {
      /* ignore transient errors */
    }
  }

  async function loadRecordings() {
    try {
      const data = await api("/api/recordings");
      const items = data.items || [];
      $("#rec-count").textContent = String(items.length);
      const list = $("#rec-list");
      if (!items.length) {
        list.innerHTML = '<li class="empty">暂无录像</li>';
        return;
      }
      list.innerHTML = items
        .map(
          (item) => `
        <li class="rec-item">
          <a href="${escapeHtml(item.url)}" target="_blank" rel="noopener" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</a>
          <span class="size">${escapeHtml(item.sizeText)}</span>
          <button class="del link" type="button" data-name="${escapeHtml(item.name)}" title="删除">✕</button>
        </li>`
        )
        .join("");
    } catch (_) {
      /* ignore transient errors */
    }
  }

  // ---------------------------------------------------------------- actions
  async function takeSnapshot() {
    if (!state.device) return;
    const wrap = $("#video-wrap");
    wrap.classList.remove("flash");
    void wrap.offsetWidth;
    wrap.classList.add("flash");
    try {
      const result = await api(`/api/snapshot/save?device=${enc(state.device)}`, { method: "POST" });
      toast(`截图已保存：${result.name}`);
      await loadSnapshots();
    } catch (error) {
      toast(`截图失败：${error.message}`, true);
    }
  }

  async function toggleRecording() {
    if (!state.device || state.busy) return;
    state.busy = true;
    try {
      if (state.recording) {
        const result = await api(`/api/record/stop?device=${enc(state.device)}`, { method: "POST" });
        toast(`录像已保存：${result.name}（${fmtDuration(result.seconds)}）`);
        state.recording = null;
        renderRecording(null);
        await loadRecordings();
      } else {
        const result = await api(`/api/record/start?device=${enc(state.device)}`, { method: "POST" });
        toast(`开始录像：${result.name}`);
        state.recording = { name: result.name, seconds: 0 };
        renderRecording(state.recording);
      }
      await pollStatus();
    } catch (error) {
      toast(`录像操作失败：${error.message}`, true);
    } finally {
      state.busy = false;
    }
  }

  async function toggleMotion() {
    if (!state.device) return;
    const target = !state.motionEnabled;
    try {
      await api(`/api/motion?device=${enc(state.device)}&enabled=${target}`, { method: "POST" });
      state.motionEnabled = target;
      updateMotionUi(false);
      toast(target ? "移动侦测已开启，检测到移动时会记录事件" : "移动侦测已关闭");
      await loadEvents();
    } catch (error) {
      toast(`切换失败：${error.message}`, true);
    }
  }

  function toggleSound() {
    state.sound = !state.sound;
    localStorage.setItem("monitor.sound", state.sound ? "1" : "0");
    $("#btn-sound").classList.toggle("on", state.sound);
    toast(state.sound ? "移动报警音已开启" : "移动报警音已关闭");
    if (state.sound) beep();
  }

  // ---------------------------------------------------------------- events wiring
  function bindUi() {
    $("#device-select").addEventListener("change", (event) => {
      state.device = event.target.value;
      localStorage.setItem("monitor.device", state.device);
      state.recording = null;
      renderRecording(null);
      startStream();
      pollStatus();
    });

    $("#refresh-devices").addEventListener("click", refreshDevices);
    $("#btn-snapshot").addEventListener("click", takeSnapshot);
    $("#btn-record").addEventListener("click", toggleRecording);
    $("#btn-motion").addEventListener("click", toggleMotion);
    $("#btn-sound").addEventListener("click", toggleSound);
    $("#clear-events").addEventListener("click", clearEvents);

    $("#snap-grid").addEventListener("click", async (event) => {
      const button = event.target.closest(".del");
      if (!button) return;
      event.preventDefault();
      if (!window.confirm("删除这张截图？")) return;
      try {
        await api(`/api/snapshots/${enc(button.dataset.name)}`, { method: "DELETE" });
        await loadSnapshots();
        toast("截图已删除");
      } catch (error) {
        toast(`删除失败：${error.message}`, true);
      }
    });

    $("#rec-list").addEventListener("click", async (event) => {
      const button = event.target.closest(".del");
      if (!button) return;
      event.preventDefault();
      if (!window.confirm("删除这个录像文件？")) return;
      try {
        await api(`/api/recordings/${enc(button.dataset.name)}`, { method: "DELETE" });
        await loadRecordings();
        toast("录像已删除");
      } catch (error) {
        toast(`删除失败：${error.message}`, true);
      }
    });

    document.addEventListener("keydown", (event) => {
      const tag = (event.target.tagName || "").toLowerCase();
      if (["input", "select", "textarea"].includes(tag) || event.metaKey || event.ctrlKey || event.altKey) return;
      const key = event.key.toLowerCase();
      if (key === "s") {
        event.preventDefault();
        takeSnapshot();
      } else if (key === "r") {
        event.preventDefault();
        toggleRecording();
      } else if (key === "m") {
        event.preventDefault();
        toggleMotion();
      }
    });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) {
        pollStatus();
        loadEvents();
      }
    });
  }

  function tickClock() {
    $("#clock").textContent = new Date().toLocaleTimeString("zh-CN", { hour12: false });
  }

  // 只读桥接：供独立的客户对话组件复用现有 toast，不改变原有行为。
  window.MonitorUI = Object.freeze({ toast });

  async function init() {
    bindUi();
    $("#btn-sound").classList.toggle("on", state.sound);
    tickClock();
    setInterval(tickClock, 1000);
    await loadDevices();
    await Promise.all([loadEvents(), loadSnapshots(), loadRecordings()]);
    setInterval(pollStatus, 1500);
  }

  init();
})();
