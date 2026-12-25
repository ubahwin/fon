(() => {
  const component = window.__FON_COMPONENT__;
  const harness = window.parent.FonDebug;
  if (!component || !harness) throw new Error("Компонент запущен вне стенда Фона");

  const runtimeListeners = new Set();
  const statusListeners = new Set();
  const removedListeners = new Set();
  const updatedListeners = new Set();
  const notifications = [];
  const webNotifications = [];
  let microphoneEnabled = true;
  const notificationEvents = { clicked: event(), buttonClicked: event(), closed: event() };

  function event() {
    const listeners = new Set();
    return {
      addListener: (listener) => listeners.add(listener),
      removeListener: (listener) => listeners.delete(listener),
      emit: (...payload) => listeners.forEach((listener) => listener(...payload)),
    };
  }

  window.__fonReceive = (message) => new Promise((resolve, reject) => {
    let settled = false;
    let asyncResponse = false;
    const finish = (response) => {
      if (settled) return;
      settled = true;
      resolve(response);
    };
    const timeout = setTimeout(() => {
      if (!settled) {
        settled = true;
        reject(new Error(`${component}: ответ на ${message.type} не получен за 8 секунд`));
      }
    }, 8000);

    try {
      for (const listener of runtimeListeners) {
        const result = listener(message, { id: `debug-${component}` }, (response) => {
          clearTimeout(timeout);
          finish(response);
        });
        asyncResponse ||= result === true;
      }
      if (!asyncResponse && !settled) {
        clearTimeout(timeout);
        finish(undefined);
      }
    } catch (error) {
      clearTimeout(timeout);
      settled = true;
      reject(error);
    }
  });

  const runtime = {
    onMessage: {
      addListener: (listener) => runtimeListeners.add(listener),
      removeListener: (listener) => runtimeListeners.delete(listener),
    },
    sendMessage: (message) => harness.send(component, message),
    getURL: (path) => `/extension/${path}`,
  };

  window.chrome = {
    runtime,
    tabs: {
      query: async (query) => {
        harness.log(component, "chrome.tabs.query", query);
        return [{ ...harness.activeTab, active: true }];
      },
      get: async (tabId) => {
        harness.log(component, "chrome.tabs.get", { tabId });
        if (tabId !== harness.activeTab.id) throw new Error(`Вкладка ${tabId} не найдена`);
        return { ...harness.activeTab };
      },
      update: async (tabId, patch) => {
        harness.log(component, "chrome.tabs.update", { tabId, ...patch });
        return { ...harness.activeTab, ...patch };
      },
      create: async (options) => {
        harness.log(component, "chrome.tabs.create", options);
        return { id: 100, ...options };
      },
      onRemoved: {
        addListener: (listener) => removedListeners.add(listener),
        removeListener: (listener) => removedListeners.delete(listener),
      },
      onUpdated: {
        addListener: (listener) => updatedListeners.add(listener),
        removeListener: (listener) => updatedListeners.delete(listener),
      },
    },
    scripting: {
      executeScript: async (options) => {
        const action = options.args?.[0] || "status";
        if (action === "toggle") microphoneEnabled = !microphoneEnabled;
        harness.log(component, "chrome.scripting.executeScript", { target: options.target, action });
        return [{ result: { found: true, enabled: microphoneEnabled, clicked: action === "toggle" } }];
      },
    },
    windows: {
      update: async (windowId, patch) => {
        harness.log(component, "chrome.windows.update", { windowId, ...patch });
        return { id: windowId, ...patch };
      },
    },
    storage: {
      local: {
        get: async (key) => ({ [key]: structuredClone(harness.storage[key]) }),
        set: async (values) => {
          Object.assign(harness.storage, structuredClone(values));
          harness.log(component, "chrome.storage.local.set", values);
          harness.renderState(values["fon.extensionState"]);
        },
      },
    },
    offscreen: {
      hasDocument: async () => harness.readyComponents.has("offscreen"),
      createDocument: async (options) => {
        harness.log(component, "chrome.offscreen.createDocument", options);
        if (!harness.readyComponents.has("offscreen")) throw new Error("Offscreen iframe не загружен");
      },
    },
    tabCapture: {
      getMediaStreamId: async (options) => {
        harness.log(component, "chrome.tabCapture.getMediaStreamId", options);
        return "debug-tab-stream";
      },
      onStatusChanged: {
        addListener: (listener) => statusListeners.add(listener),
        removeListener: (listener) => statusListeners.delete(listener),
      },
    },
    notifications: {
      create: async (idOrOptions, maybeOptions) => {
        const suppliedId = typeof idOrOptions === "string" ? idOrOptions : "";
        const options = typeof idOrOptions === "string" ? maybeOptions : idOrOptions;
        const id = suppliedId || `debug-notification-${notifications.length + 1}`;
        const existing = notifications.findIndex((item) => item.id === id);
        const record = { id, options: structuredClone(options) };
        if (existing >= 0) notifications[existing] = record;
        else notifications.push(record);
        harness.log(component, "chrome.notifications.create", record);
        return id;
      },
      clear: async (id) => {
        const existing = notifications.findIndex((item) => item.id === id);
        if (existing >= 0) notifications.splice(existing, 1);
        harness.log(component, "chrome.notifications.clear", { id, existed: existing >= 0 });
        if (existing >= 0) notificationEvents.closed.emit(id, false);
        return existing >= 0;
      },
      getPermissionLevel: async () => "granted",
      onClicked: {
        addListener: (listener) => notificationEvents.clicked.addListener(listener),
        removeListener: (listener) => notificationEvents.clicked.delete(listener),
      },
      onButtonClicked: {
        addListener: (listener) => notificationEvents.buttonClicked.addListener(listener),
        removeListener: (listener) => notificationEvents.buttonClicked.delete(listener),
      },
      onClosed: {
        addListener: (listener) => notificationEvents.closed.addListener(listener),
        removeListener: (listener) => notificationEvents.closed.delete(listener),
      },
    },
  };

  window.registration = {
    showNotification: async (title, options) => {
      if (window.__fonWebNotificationsDisabled) throw new Error("Web Notifications отключены сценарием стенда");
      const record = {
        title,
        options: structuredClone(options),
        tag: options.tag,
        data: structuredClone(options.data),
        close: () => {
          const index = webNotifications.indexOf(record);
          if (index >= 0) webNotifications.splice(index, 1);
        },
      };
      const existing = webNotifications.findIndex((item) => item.tag === record.tag);
      if (existing >= 0) webNotifications[existing] = record;
      else webNotifications.push(record);
      harness.log(component, "registration.showNotification", { title, options });
    },
    getNotifications: async ({ tag } = {}) => webNotifications.filter((item) => !tag || item.tag === tag),
  };

  window.__fonNotifications = notifications;
  window.__fonWebNotifications = webNotifications;
  window.__fonEmitChromeEvent = (name, payload) => {
    if (name === "tabCapture.onStatusChanged") statusListeners.forEach((listener) => listener(payload));
    if (name === "tabs.onRemoved") removedListeners.forEach((listener) => listener(payload));
    if (name === "tabs.onUpdated") updatedListeners.forEach((listener) => listener(...payload));
    if (name === "notifications.onClicked") notificationEvents.clicked.emit(payload);
    if (name === "notifications.onButtonClicked") notificationEvents.buttonClicked.emit(...payload);
    if (name === "notifications.onClosed") notificationEvents.closed.emit(...payload);
    if (name === "notificationclick") {
      const notification = webNotifications.find((item) => item.tag === payload);
      if (!notification) throw new Error(`Web-уведомление ${payload} не найдено`);
      const clickEvent = new Event("notificationclick");
      clickEvent.notification = notification;
      clickEvent.waitUntil = (promise) => promise.catch((error) => { throw error; });
      window.dispatchEvent(clickEvent);
    }
  };

  window.fetch = async (url, options = {}) => {
    harness.log(component, "fetch", { url, options: { ...options, signal: undefined } });
    if (options.method === "DELETE" && String(url).includes("/sessions/")) {
      return {
        ok: true,
        status: 204,
        json: async () => ({}),
        text: async () => "",
      };
    }
    if (String(url).includes("/sessions/") && String(url).includes("/transcript")) {
      const content = "# Тестовый созвон\n\n[00:00:00] Вань, проверь экспорт.\n";
      return {
        ok: true,
        status: 200,
        json: async () => ({}),
        text: async () => content,
        blob: async () => new Blob([content], { type: "text/markdown" }),
      };
    }
    const outcome = harness.healthScenario();
    return {
      ok: outcome.ok,
      status: outcome.status,
      json: async () => outcome.body,
    };
  };

  class DebugWebSocket {
    static CONNECTING = 0;
    static OPEN = 1;
    static CLOSING = 2;
    static CLOSED = 3;
    CONNECTING = 0;
    OPEN = 1;
    CLOSING = 2;
    CLOSED = 3;

    constructor(url) {
      this.url = url;
      this.binaryType = "blob";
      this.readyState = DebugWebSocket.CONNECTING;
      this.bufferedAmount = 0;
      this.listeners = new Map();
      this.id = crypto.randomUUID();
      harness.sockets.add(this);
      harness.wsOpen(this);
    }

    addEventListener(type, listener) {
      if (!this.listeners.has(type)) this.listeners.set(type, new Set());
      this.listeners.get(type).add(listener);
    }

    removeEventListener(type, listener) {
      this.listeners.get(type)?.delete(listener);
    }

    emit(type, init = {}) {
      const event = type === "message"
        ? new MessageEvent(type, { data: init.data })
        : new CloseEvent(type, { code: init.code, reason: init.reason, wasClean: init.wasClean });
      this.listeners.get(type)?.forEach((listener) => listener.call(this, event));
    }

    receive(payload) {
      if (this.readyState !== DebugWebSocket.OPEN) return;
      this.emit("message", { data: typeof payload === "string" ? payload : JSON.stringify(payload) });
    }

    send(data) {
      if (this.readyState !== DebugWebSocket.OPEN) throw new Error("WebSocket ещё не открыт");
      harness.wsSend(this, data);
    }

    close(code = 1000, reason = "") {
      if (this.readyState === DebugWebSocket.CLOSED) return;
      this.readyState = DebugWebSocket.CLOSING;
      harness.wsClose(this, code, reason);
      this.readyState = DebugWebSocket.CLOSED;
      this.emit("close", { code, reason, wasClean: code === 1000 });
      harness.sockets.delete(this);
    }
  }

  window.WebSocket = DebugWebSocket;

  if (component === "offscreen") {
    const mediaDevices = {
      getUserMedia: async (constraints) => {
        harness.log(component, "navigator.mediaDevices.getUserMedia", constraints);
        const context = new AudioContext();
        const oscillator = context.createOscillator();
        const gain = context.createGain();
        const destination = context.createMediaStreamDestination();
        oscillator.frequency.value = 440;
        gain.gain.value = 0.08;
        oscillator.connect(gain).connect(destination);
        oscillator.start();
        await context.resume();
        const stream = destination.stream;
        stream.getAudioTracks().forEach((track) => {
          const stop = track.stop.bind(track);
          track.stop = () => {
            stop();
            oscillator.stop();
            void context.close();
          };
        });
        return stream;
      },
    };
    Object.defineProperty(navigator, "mediaDevices", { value: mediaDevices, configurable: true });
  }

  window.addEventListener("error", (event) => {
    harness.log(component, "page.error", { message: event.message }, "error");
  });
  window.addEventListener("unhandledrejection", (event) => {
    harness.log(component, "unhandledrejection", { message: String(event.reason) }, "error");
  });

  harness.register(component, window);
  window.addEventListener("load", () => harness.markReady(component));
})();
