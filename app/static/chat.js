/* 视野 · WebCam Monitor — 客户对话（浏览器本地会话，仅文本） */
(() => {
  "use strict";

  const STORAGE_KEY = "monitor.chat.v1";
  const STORAGE_VERSION = 1;
  const MAX_LEN = 500;
  const MAX_MESSAGES = 200;
  const MAX_INPUT_HEIGHT = 84;
  const AUTHOR_LABEL = { customer: "客户：", agent: "我：" };
  const AUTHOR_AVATAR = { customer: "客", agent: "我" };

  const log = document.getElementById("chat-log");
  const input = document.getElementById("chat-input");
  const sendButton = document.getElementById("chat-send");
  const counter = document.getElementById("chat-counter");
  const status = document.getElementById("chat-status");

  // 静态资源缺失或页面结构变化时不抛错，仪表盘其余功能照常工作。
  if (!log || !input || !sendButton || !counter) return;

  let messages = [];
  let composing = false;
  let storageOk = true;
  let lastRenderedDay = null;
  let idSeq = 0;
  let limitNotified = false;
  let fallbackToastTimer = null;
  const notified = new Set();

  // ---------------------------------------------------------------- utils
  function pad2(value) {
    return String(value).padStart(2, "0");
  }

  function charsOf(text) {
    return Array.from(text);
  }

  function makeId(at) {
    idSeq += 1;
    return `m-${at}-${idSeq}`;
  }

  function formatClock(at) {
    const date = new Date(at);
    return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
  }

  function dayKey(at) {
    const date = new Date(at);
    return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
  }

  function dateLabel(at) {
    const date = new Date(at);
    const now = new Date();
    const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
    const target = Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
    const diffDays = Math.round((today - target) / 86400000);
    if (diffDays === 0) return "今天";
    if (diffDays === 1) return "昨天";
    if (date.getFullYear() === now.getFullYear()) return `${date.getMonth() + 1}月${date.getDate()}日`;
    return `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日`;
  }

  function notify(message, isError = false) {
    const bridge = window.MonitorUI;
    if (bridge && typeof bridge.toast === "function") {
      try {
        bridge.toast(message, isError);
        return;
      } catch (_) {
        /* 桥接异常时退回页面内状态区 */
      }
    }
    // 桥接缺失（例如 app.js 初始化失败）时仍给出可见提示，而不是只写隐藏状态区。
    if (status) status.textContent = message;
    const toastEl = document.getElementById("toast");
    if (toastEl) {
      toastEl.textContent = message;
      toastEl.classList.toggle("error", Boolean(isError));
      toastEl.classList.add("show");
      if (fallbackToastTimer) clearTimeout(fallbackToastTimer);
      fallbackToastTimer = setTimeout(() => {
        fallbackToastTimer = null;
        toastEl.classList.remove("show");
      }, 3200);
    }
  }

  function notifyOnce(key, message, isError = false) {
    if (notified.has(key)) return;
    notified.add(key);
    notify(message, isError);
  }

  function nextFrame(callback) {
    if (typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(callback);
    } else {
      callback();
    }
  }

  // ---------------------------------------------------------------- persistence
  function normalizeText(value) {
    if (typeof value !== "string") return null;
    const text = charsOf(value).slice(0, MAX_LEN).join("");
    return text.trim() ? text : null;
  }

  function normalizeMessage(item) {
    if (!item || typeof item !== "object" || Array.isArray(item)) return null;
    const author = item.author;
    if (author !== "customer" && author !== "agent") return null;
    const text = normalizeText(item.text);
    if (text === null) return null;
    if (typeof item.at !== "number" || !Number.isFinite(item.at) || item.at <= 0) return null;
    if (Number.isNaN(new Date(item.at).getTime())) return null;
    const id = typeof item.id === "string" && item.id ? item.id : makeId(item.at);
    return { id, author, text, at: item.at };
  }

  function parseStored(raw) {
    let data;
    try {
      data = JSON.parse(raw);
    } catch (_) {
      return { status: "corrupt" };
    }
    if (!data || typeof data !== "object" || Array.isArray(data)) return { status: "corrupt" };
    if (data.version !== STORAGE_VERSION || !Array.isArray(data.messages)) return { status: "corrupt" };
    if (data.messages.length === 0) return { status: "ok", messages: [], dirty: false };

    const normalized = [];
    for (const item of data.messages) {
      const message = normalizeMessage(item);
      if (message) normalized.push(message);
    }
    if (normalized.length === 0) return { status: "corrupt" };

    // 条数相同也可能发生文本截断、补 id、排序等规范化，这些都应回写清理。
    let dirty = normalized.length !== data.messages.length;
    if (!dirty) {
      for (let i = 0; i < normalized.length; i += 1) {
        const original = data.messages[i];
        const item = normalized[i];
        if (
          original.id !== item.id ||
          original.author !== item.author ||
          original.text !== item.text ||
          original.at !== item.at
        ) {
          dirty = true;
          break;
        }
      }
    }

    const sorted = normalized.slice().sort((a, b) => a.at - b.at);
    if (!dirty) {
      for (let i = 0; i < sorted.length; i += 1) {
        if (sorted[i] !== normalized[i]) {
          dirty = true;
          break;
        }
      }
    }
    if (sorted.length > MAX_MESSAGES) dirty = true;

    return { status: "ok", messages: sorted.slice(-MAX_MESSAGES), dirty };
  }

  function seedMessages() {
    const now = Date.now();
    return [
      {
        id: makeId(now - 120000),
        author: "customer",
        text: "您好，我想咨询一下监控画面的情况。",
        at: now - 120000,
      },
      {
        id: makeId(now - 60000),
        author: "agent",
        text: "您好，我在，请讲。",
        at: now - 60000,
      },
    ];
  }

  function persist() {
    if (!storageOk) return false;
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: STORAGE_VERSION, messages }));
      return true;
    } catch (_) {
      storageOk = false;
      notifyOnce("save", "聊天记录保存失败，消息仅在当前页面保留", true);
      return false;
    }
  }

  function readStorage() {
    let raw;
    try {
      raw = localStorage.getItem(STORAGE_KEY);
    } catch (_) {
      storageOk = false;
      messages = seedMessages();
      notifyOnce("read", "无法读取本地存储，聊天记录仅在当前页面保留", true);
      return;
    }

    if (raw === null) {
      messages = seedMessages();
      persist();
      return;
    }

    const parsed = parseStored(raw);
    if (parsed.status !== "ok") {
      messages = seedMessages();
      persist();
      notifyOnce("corrupt", "本地聊天记录异常，已重置为示例对话", true);
      return;
    }
    messages = parsed.messages;
    if (parsed.dirty) persist();
  }

  // ---------------------------------------------------------------- rendering
  function createDaySeparator(at) {
    const wrap = document.createElement("div");
    wrap.className = "chat-day";
    const label = document.createElement("span");
    label.textContent = dateLabel(at);
    wrap.appendChild(label);
    return wrap;
  }

  function createMessageNode(message) {
    const row = document.createElement("div");
    row.className = `chat-msg chat-msg--${message.author}`;

    const avatar = document.createElement("span");
    avatar.className = `chat-avatar chat-avatar--${message.author}`;
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = AUTHOR_AVATAR[message.author];

    const bubbleWrap = document.createElement("div");
    bubbleWrap.className = "chat-bubble-wrap";

    const bubble = document.createElement("div");
    bubble.className = "chat-bubble";

    // 发送者语义只通过 textContent 写入，左右位置和颜色不是唯一线索。
    const speaker = document.createElement("span");
    speaker.className = "sr-only";
    speaker.textContent = AUTHOR_LABEL[message.author];

    const text = document.createElement("span");
    text.className = "chat-text";
    text.textContent = message.text;

    bubble.appendChild(speaker);
    bubble.appendChild(text);

    const time = document.createElement("time");
    time.className = "chat-time";
    time.dateTime = new Date(message.at).toISOString();
    time.textContent = formatClock(message.at);

    bubbleWrap.appendChild(bubble);
    bubbleWrap.appendChild(time);
    row.appendChild(avatar);
    row.appendChild(bubbleWrap);
    return row;
  }

  function renderAll() {
    log.textContent = "";
    lastRenderedDay = null;

    if (messages.length === 0) {
      const empty = document.createElement("p");
      empty.className = "chat-empty";
      empty.textContent = "暂无消息，发送第一条消息开始沟通";
      log.appendChild(empty);
      return;
    }

    const fragment = document.createDocumentFragment();
    for (const message of messages) {
      const day = dayKey(message.at);
      if (day !== lastRenderedDay) {
        fragment.appendChild(createDaySeparator(message.at));
        lastRenderedDay = day;
      }
      fragment.appendChild(createMessageNode(message));
    }
    log.appendChild(fragment);
  }

  function appendMessage(message) {
    const empty = log.querySelector(".chat-empty");
    if (empty) empty.remove();

    const day = dayKey(message.at);
    if (day !== lastRenderedDay) {
      log.appendChild(createDaySeparator(message.at));
      lastRenderedDay = day;
    }
    log.appendChild(createMessageNode(message));
  }

  // 达到 200 条上限后只移除最旧的 DOM 节点，避免每次发送都全量重建 live region。
  function pruneOldestDom(count) {
    for (let i = 0; i < count; i += 1) {
      const first = log.querySelector(".chat-msg");
      if (!first) return;
      const day = first.previousElementSibling;
      first.remove();
      if (day && day.classList.contains("chat-day")) {
        const next = day.nextElementSibling;
        if (!next || !next.classList.contains("chat-msg")) day.remove();
      }
    }
  }

  function prefersReducedMotion() {
    return (
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  }

  function scrollToBottom(smooth) {
    const behavior = smooth && !prefersReducedMotion() ? "smooth" : "auto";
    try {
      log.scrollTo({ top: log.scrollHeight, behavior });
    } catch (_) {
      log.scrollTop = log.scrollHeight;
    }
  }

  // ---------------------------------------------------------------- composer
  function updateComposer() {
    counter.textContent = `${charsOf(input.value).length}/${MAX_LEN}`;
    sendButton.disabled = input.value.trim().length === 0;
  }

  function autoGrow() {
    input.style.height = "auto";
    const nextHeight = Math.min(input.scrollHeight || 0, MAX_INPUT_HEIGHT);
    if (nextHeight > 0) input.style.height = `${nextHeight}px`;
    input.style.overflowY = input.scrollHeight > MAX_INPUT_HEIGHT ? "auto" : "hidden";
  }

  function resetInputHeight() {
    input.style.height = "";
    input.style.overflowY = "hidden";
  }

  function enforceLimit() {
    const chars = charsOf(input.value);
    if (chars.length > MAX_LEN) {
      input.value = chars.slice(0, MAX_LEN).join("");
      if (!limitNotified) {
        limitNotified = true;
        notify(`单条消息最多 ${MAX_LEN} 个字符，已截断`);
      }
    } else if (chars.length < MAX_LEN) {
      limitNotified = false;
    }
  }

  function send() {
    if (composing) return;
    enforceLimit();

    const text = input.value.trim();
    if (!text) {
      updateComposer();
      return;
    }

    const at = Date.now();
    const message = { id: makeId(at), author: "agent", text, at };

    // 正常路径按时间单调递增，直接追加；只有时钟回拨等异常造成乱序时才重排。
    let insertAt = messages.length;
    while (insertAt > 0 && messages[insertAt - 1].at > at) insertAt -= 1;
    const outOfOrder = insertAt !== messages.length;
    messages.splice(insertAt, 0, message);

    if (outOfOrder) {
      // 上限裁剪时永远保留刚发送的消息，避免时钟异常导致用户消息消失。
      while (messages.length > MAX_MESSAGES) {
        if (messages[0] === message) messages.splice(1, 1);
        else messages.shift();
      }
      renderAll();
    } else {
      appendMessage(message);
      const overflow = messages.length - MAX_MESSAGES;
      if (overflow > 0) {
        messages = messages.slice(-MAX_MESSAGES);
        pruneOldestDom(overflow);
      }
    }
    persist();

    input.value = "";
    limitNotified = false;
    resetInputHeight();
    updateComposer();
    if (typeof input.focus === "function") input.focus();
    nextFrame(() => scrollToBottom(true));
  }

  // ---------------------------------------------------------------- wiring
  input.addEventListener("input", () => {
    if (!composing) enforceLimit();
    autoGrow();
    updateComposer();
  });

  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey) return;
    if (composing || event.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    send();
  });

  input.addEventListener("compositionstart", () => {
    composing = true;
  });

  input.addEventListener("compositionend", () => {
    composing = false;
    enforceLimit();
    autoGrow();
    updateComposer();
  });

  sendButton.addEventListener("click", send);

  // ---------------------------------------------------------------- init
  function init() {
    readStorage();
    renderAll();
    updateComposer();
    nextFrame(() => scrollToBottom(false));
  }

  try {
    init();
  } catch (error) {
    console.error("客户对话初始化失败", error);
  }
})();
