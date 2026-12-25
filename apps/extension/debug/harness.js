(() => {
  const byId = (id) => document.getElementById(id);
  const components = new Map();
  const readyComponents = new Set();
  const readyResolvers = new Map();
  const sockets = new Set();
  const sessions = new Set();
  const entries = [];
  let currentState = {};
  let pcmCount = 0;
  let pcmBytes = 0;

  function safeData(value) {
    if (value === undefined) return "";
    return JSON.stringify(value, (key, item) => key === "auth_token" || key.toLowerCase() === "x-fon-token" ? "••••" : item, 2);
  }

  function renderLog() {
    const filter = byId("filter").value;
    const logElement = byId("log");
    logElement.replaceChildren();
    entries.filter((entry) => filter === "all" || entry.category === filter || (filter === "json" && entry.category === "response")).forEach((entry) => {
      const row = document.createElement("article");
      row.className = `log-entry ${entry.category}`;
      const meta = document.createElement("div");
      meta.className = "meta";
      meta.textContent = `${entry.time} · ${entry.source}`;
      const kind = document.createElement("span");
      kind.className = "kind";
      kind.textContent = entry.action;
      meta.appendChild(kind);
      const data = document.createElement("pre");
      data.textContent = entry.data;
      row.append(meta, data);
      logElement.appendChild(row);
    });
    logElement.scrollTop = logElement.scrollHeight;
  }

  function log(source, action, data, category = "json") {
    if (action.includes("error") || action.includes("failed") || category === "error") category = "error";
    else if (action.includes("state") || action.includes("storage")) category = "state";
    else if (action === "pcm") category = "pcm";
    const entry = {
      time: new Date().toLocaleTimeString("ru-RU", { hour12: false, fractionalSecondDigits: 3 }),
      source,
      action,
      data: safeData(data),
      category,
    };
    entries.push(entry);
    if (entries.length > 500) entries.shift();
    renderLog();
  }

  function renderState(state) {
    if (!state) return;
    currentState = structuredClone(state);
    byId("state").textContent = JSON.stringify(currentState, null, 2);
  }

  function route(source, message, explicitTarget) {
    if (explicitTarget) return explicitTarget;
    if (source === "popup" || source === "details") return "background";
    if (source === "offscreen") return "background";
    if (source === "background") {
      if (message.type === "state.changed") return "popup";
      if (message.type?.startsWith("offscreen.")) return "offscreen";
    }
    return null;
  }

  async function send(source, message, explicitTarget) {
    if (!explicitTarget && source === "background" && message.type === "state.changed") {
      for (const target of ["popup", "details"]) {
        if (readyComponents.has(target)) await send(source, message, target);
      }
      return undefined;
    }
    const target = route(source, message, explicitTarget);
    log(source, `→ ${target || "без получателя"} · ${message.type}`, message, "json");
    const receiver = components.get(target);
    if (!receiver || !readyComponents.has(target)) {
      const error = new Error(`Получатель ${target || "не найден"} не готов`);
      log(source, "runtime.error", { message: error.message }, "error");
      throw error;
    }
    try {
      const response = await receiver.__fonReceive(structuredClone(message));
      log(target, `← ${source} · ответ ${message.type}`, response, "response");
      if (response?.state) renderState(response.state);
      return response;
    } catch (error) {
      log(target, "runtime.error", { message: error instanceof Error ? error.message : String(error) }, "error");
      throw error;
    }
  }

  function register(component, window) {
    components.set(component, window);
    log(component, "component.registered", {}, "state");
    updateStatus();
  }

  function markReady(component) {
    readyComponents.add(component);
    log(component, "component.ready", {}, "state");
    readyResolvers.get(component)?.();
    updateStatus();
  }

  function updateStatus() {
    byId("component-status").textContent = ["background", "offscreen", "popup", "details"]
      .map((name) => `${name}: ${readyComponents.has(name) ? "готов" : "загрузка"}`).join(" · ");
    byId("session-count").textContent = String(sessions.size);
  }

  function scenario() {
    return byId("scenario").value;
  }

  function envelope(type, sessionId, payload = {}) {
    return { v: 1, type, session_id: sessionId, event_id: crypto.randomUUID(), ts: new Date().toISOString(), payload };
  }

  function wsOpen(socket) {
    log("offscreen", "ws.connecting", { url: socket.url }, "json");
    setTimeout(() => {
      if (scenario() === "ws-offline") {
        log("service-stub", "ws.error", { message: "Смоделирован отказ WebSocket" }, "error");
        socket.emit("error");
        socket.readyState = 3;
        socket.emit("close", { code: 1006, reason: "debug offline", wasClean: false });
        sockets.delete(socket);
        return;
      }
      socket.readyState = 1;
      log("service-stub", "ws.open", { url: socket.url }, "json");
      socket.emit("open");
    }, 25);
  }

  function wsSend(socket, data) {
    if (typeof data === "string") {
      let message;
      try { message = JSON.parse(data); } catch { message = { raw: data }; }
      log("offscreen", `→ service-stub · ${message.type || "JSON"}`, message, "json");
      if (message.type === "session.start") {
        socket.sessionId = message.session_id;
        sessions.add(message.session_id);
        updateStatus();
        if (scenario() === "no-accept") return;
        setTimeout(() => {
          if (scenario() === "server-error") {
            socket.receive(envelope("session.error", message.session_id, { message: "Смоделированная ошибка сервиса" }));
          } else {
            socket.receive(envelope("session.accepted", message.session_id, { asr_ready: false, llm_ready: false }));
          }
        }, 35);
      } else if (message.type === "session.stop") {
        setTimeout(() => socket.receive(envelope("session.ended", message.session_id, { reason: message.payload?.reason })), 20);
      }
      return;
    }

    const bytes = data instanceof ArrayBuffer ? data.byteLength : data?.byteLength || 0;
    const samples = new Int16Array(data);
    let sum = 0;
    const stride = Math.max(1, Math.floor(samples.length / 256));
    let count = 0;
    for (let index = 0; index < samples.length; index += stride) {
      sum += (samples[index] / 32768) ** 2;
      count += 1;
    }
    const rms = count ? Math.sqrt(sum / count) : 0;
    pcmCount += 1;
    pcmBytes += bytes;
    byId("pcm-count").textContent = String(pcmCount);
    byId("pcm-bytes").textContent = `${(pcmBytes / 1024).toFixed(1)} КБ`;
    byId("pcm-rms").textContent = rms.toFixed(4);
    log("offscreen", "pcm", { frame: pcmCount, bytes, samples: samples.length, rms: Number(rms.toFixed(5)) }, "pcm");
  }

  function wsClose(socket, code, reason) {
    log("offscreen", "ws.close", { code, reason }, "json");
  }

  function serverEmit(type, payload) {
    const socket = [...sockets].at(-1);
    if (!socket || socket.readyState !== 1 || !socket.sessionId) {
      log("service-stub", "ws.error", { message: "Нет активной сессии для ответа" }, "error");
      return;
    }
    log("service-stub", `→ offscreen · ${type}`, payload, "json");
    socket.receive(envelope(type, socket.sessionId, payload));
  }

  async function loadComponent(component, frameId, url) {
    const ready = new Promise((resolve) => readyResolvers.set(component, resolve));
    byId(frameId).src = url;
    await ready;
  }

  async function call(source, target, message) {
    try { return await send(source, message, target); } catch { return undefined; }
  }

  window.FonDebug = {
    activeTab: { id: 42, windowId: 7, title: "Тестовый созвон · Телемост", url: "https://telemost.example/call" },
    storage: {},
    components,
    readyComponents,
    sockets,
    entries,
    send,
    register,
    markReady,
    log,
    renderState,
    healthScenario: () => scenario() === "health-offline"
      ? { ok: false, status: 503, body: { status: "offline" } }
      : { ok: true, status: 200, body: { status: "ok" } },
    wsOpen,
    wsSend,
    wsClose,
    serverEmit,
    getState: () => structuredClone(currentState),
    getPcmStats: () => ({ count: pcmCount, bytes: pcmBytes }),
  };

  byId("filter").addEventListener("change", renderLog);
  byId("clear-log").addEventListener("click", () => { entries.length = 0; renderLog(); });
  byId("reset").addEventListener("click", () => location.reload());
  document.querySelectorAll("[data-command]").forEach((button) => {
    button.addEventListener("click", () => {
      const commands = {
        start: { type: "session.start", tabId: 42 },
        state: { type: "session.getState" },
        stop: { type: "session.stop" },
        focus: { type: "meeting.focus" },
      };
      void call("direct", "background", commands[button.dataset.command]);
    });
  });
  byId("tab-removed").addEventListener("click", () => {
    components.get("background")?.__fonEmitChromeEvent("tabs.onRemoved", 42);
  });
  byId("tab-navigated").addEventListener("click", () => {
    components.get("background")?.__fonEmitChromeEvent("tabs.onUpdated", [42, { url: "https://telemost.example/other" }]);
  });
  byId("offscreen-start").addEventListener("click", () => {
    void call("direct", "offscreen", {
      type: "offscreen.start",
      payload: {
        sessionId: crypto.randomUUID(),
        streamId: "debug-direct-stream",
        tab: { title: "Прямой тест offscreen", url: "https://meet.example/direct" },
        volume: 0,
      },
    });
  });
  byId("offscreen-stop").addEventListener("click", () => void call("direct", "offscreen", { type: "offscreen.stop", reason: "debug_stop" }));
  byId("offscreen-volume").addEventListener("click", () => void call("direct", "offscreen", { type: "offscreen.volume", volume: 0.35 }));
  byId("offscreen-status").addEventListener("click", () => void call("direct", "offscreen", { type: "offscreen.status" }));
  byId("server-stats").addEventListener("click", () => serverEmit("session.stats", {
    chunks: pcmCount,
    bytes_received: pcmBytes,
    input_samples: pcmBytes / 2,
    audio_duration_ms: pcmCount * 250,
    normalized_samples: pcmCount * 4000,
    last_rms: Number(byId("pcm-rms").textContent) || 0,
  }));
  byId("server-transcript").addEventListener("click", () => serverEmit("transcript.final", {
    segment_id: "seg_000001",
    start_ms: 0,
    end_ms: 1250,
    speaker_id: null,
    text: "Ваня, iOS готов к проверке",
    revision: 1,
    is_final: true,
  }));
  byId("server-alert").addEventListener("click", () => serverEmit("alert.preview", {
    episode_id: "episode_000001",
    title: "Вас упомянули: Вань",
    body: "Вань, можешь подсказать, почему это работает?",
    state: "listening",
    revision: 1,
    sound: true,
    can_extend: true,
    trigger: { kind: "strong", matched_text: "Вань", audio_time_ms: 86000 },
    fallback_note: "Дословный контекст · без автоматической выжимки",
  }));
  byId("server-summary").addEventListener("click", () => serverEmit("alert.update", {
    episode_id: "episode_000001",
    kind: "direct_question",
    title: "Вопрос про фоновый режим iOS",
    body: "Можно ли на iOS заменить polling на push?",
    meeting_context: "Обсуждают доставку статусов обработки файлов клиентам.",
    recent_context: "Сейчас iOS-клиент периодически опрашивает API.",
    question: "Можно ли на iOS заменить polling на push?",
    state: "listening",
    llm_state: "ready",
    revision: 2,
    sound: true,
    can_extend: true,
    remaining_ms: 9000,
    summary_available: true,
    suggested_clarifications: ["Речь только про активное приложение или и про фон?"],
    fallback_note: "",
  }));
  byId("server-domain").addEventListener("click", () => serverEmit("alert.preview", {
    episode_id: "episode_domain_1",
    kind: "new_ios_topic",
    title: "Новая тема: фоновый режим iOS",
    body: "Обсуждают получение статусов в фоне.",
    meeting_context: "Обсуждают мобильный клиент.",
    recent_context: "Нужен фоновый режим iOS.",
    state: "listening",
    llm_state: "ready",
    revision: 1,
    sound: false,
    can_extend: true,
    remaining_ms: 9000,
    summary_available: true,
    topic_key: "ios-background",
    trigger: { kind: "domain", matched_text: "iOS", audio_time_ms: 90000 },
  }));
  byId("server-error").addEventListener("click", () => serverEmit("session.error", { message: "Ручная ошибка от заглушки" }));

  void (async () => {
    await loadComponent("background", "background-frame", "/extension/background/debug.html?debug=1");
    await loadComponent("offscreen", "offscreen-frame", "/extension/offscreen/index.html?debug=1");
    await loadComponent("popup", "popup-frame", "/extension/popup/index.html?debug=1");
    await loadComponent("details", "details-frame", "/extension/details/index.html?debug=1");
    log("harness", "ready", { message: "Можно нажимать кнопки" }, "state");
  })().catch((error) => log("harness", "boot.error", { message: String(error) }, "error"));
})();
