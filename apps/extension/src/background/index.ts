import { ALERT_LIFETIME_MS, assertConfiguredAuthToken, HEALTH_URL } from "../shared/config.js";
import { meetingMicrophone, type MicrophoneAction } from "../shared/microphone.js";
import { initialState, isCapturableUrl, normalizeSettings, normalizeVolume } from "../shared/state.js";
import type { AlertPayload, AudioStats, Envelope, ExtensionState, TranscriptSegment, UserSettings } from "../shared/types.js";

const STATE_KEY = "fon.extensionState";
let state = initialState();
let serverEventQueue: Promise<void> = Promise.resolve();

async function persistState(): Promise<void> {
  const persisted: ExtensionState = { ...state, stats: undefined, microphonePending: undefined };
  await chrome.storage.local.set({ [STATE_KEY]: persisted });
}

const stateReady = (async () => {
  const stored = await chrome.storage.local.get(STATE_KEY);
  const saved = stored[STATE_KEY] as ExtensionState | undefined;
  if (saved) {
    state = {
      ...initialState(),
      ...saved,
      stats: undefined,
      microphonePending: undefined,
      settings: normalizeSettings(saved.settings),
      alertHistory: Array.isArray(saved.alertHistory) ? saved.alertHistory.slice(-30) : [],
    };
  }
  if (state.phase === "starting" || state.phase === "stopping") {
    state = {
      ...state,
      phase: "error",
      lastError: "Запуск был прерван перезапуском расширения",
    };
  }
  if (state.phase === "listening" && !(await chrome.offscreen.hasDocument())) {
    state = {
      ...state,
      phase: "error",
      lastError: "Аудиозахват завершился вместе с перезапуском Chrome",
    };
  }
  if (state.lastAlert && state.alertExpiresAt && state.alertExpiresAt <= Date.now()) {
    state = { ...state, lastAlert: undefined, alertExpiresAt: undefined };
  }
  await persistState();
  scheduleAlertExpiry();
})();

let alertExpiryTimer: ReturnType<typeof setTimeout> | undefined;

function scheduleAlertExpiry(): void {
  if (alertExpiryTimer !== undefined) clearTimeout(alertExpiryTimer);
  alertExpiryTimer = undefined;
  const expiresAt = state.alertExpiresAt;
  const episodeId = state.lastAlert?.episode_id;
  if (!expiresAt || !state.lastAlert) return;
  alertExpiryTimer = setTimeout(() => {
    void expireAlert(episodeId);
  }, Math.max(0, expiresAt - Date.now()));
}

async function expireAlert(episodeId: string | undefined): Promise<void> {
  await stateReady;
  if (!state.lastAlert || state.lastAlert.episode_id !== episodeId) return;
  if (!state.alertExpiresAt || state.alertExpiresAt > Date.now()) {
    scheduleAlertExpiry();
    return;
  }
  await clearAlertNotification(episodeId);
  await updateState({ lastAlert: undefined, alertExpiresAt: undefined });
}

const NOTIFICATION_PREFIX = "fon:episode:";

function alertNotificationId(episodeId: string): string {
  return `${NOTIFICATION_PREFIX}${episodeId}`;
}

function notificationEpisodeId(notificationId: string): string | undefined {
  return notificationId.startsWith(NOTIFICATION_PREFIX)
    ? notificationId.slice(NOTIFICATION_PREFIX.length)
    : undefined;
}

function notificationOptions(alert: AlertPayload): chrome.notifications.NotificationCreateOptions {
  const canExtend = alert.state === "listening" && alert.can_extend !== false;
  const spokenText = alert.question || alert.body || "Слушаю продолжение…";
  const parts = [alert.question ? `Вопрос: ${spokenText}` : `Дословно: ${spokenText}`];
  if (alert.recent_context) parts.push(`Сейчас обсуждали: ${alert.recent_context}`);
  if (alert.meeting_context) parts.push(`Контекст встречи: ${alert.meeting_context}`);
  return {
    type: "basic",
    iconUrl: "assets/icon-128.png",
    title: alert.title,
    message: parts.join("\n\n").slice(0, 1200),
    contextMessage: canExtend ? "Фон · эпизод слушает продолжение" : "Фон · только этот Mac",
    // Не задаём requireInteraction и кнопки: их поддержка на macOS зависит от браузера.
    // Постоянство карточки определяется системным стилем уведомлений браузера.
    silent: true,
    priority: 1,
  };
}

interface WebNotificationLike {
  tag: string;
  data?: { fonNotificationId?: string };
  close: () => void;
}

interface WebNotificationRegistration {
  showNotification: (title: string, options: {
    body: string;
    icon: string;
    tag: string;
    data: { fonNotificationId: string };
    silent: boolean;
  }) => Promise<void>;
  getNotifications: (options?: { tag?: string }) => Promise<WebNotificationLike[]>;
}

function webNotificationRegistration(): WebNotificationRegistration {
  const registration = (globalThis as unknown as { registration?: WebNotificationRegistration }).registration;
  if (!registration?.showNotification || !registration.getNotifications) {
    throw new Error("Web Notifications API недоступен в этом браузере");
  }
  return registration;
}

async function showWebNotification(id: string, title: string, message: string): Promise<void> {
  await webNotificationRegistration().showNotification(title, {
    body: message,
    icon: chrome.runtime.getURL("assets/icon-128.png"),
    tag: id,
    data: { fonNotificationId: id },
    silent: true,
  });
}

async function clearAlertNotification(episodeId: string | undefined): Promise<void> {
  if (!episodeId) return;
  const id = alertNotificationId(episodeId);
  await webNotificationRegistration().getNotifications({ tag: id })
    .then((notifications) => notifications.forEach((notification) => notification.close()))
    .catch(() => undefined);
  await chrome.notifications.clear(id).catch(() => false);
}

async function showAlertNotification(alert: AlertPayload): Promise<void> {
  if (!alert.episode_id) return;
  const id = alertNotificationId(alert.episode_id);
  const options = notificationOptions(alert);
  try {
    // Dia использует отдельный системный путь для Web Notifications.
    await showWebNotification(id, options.title, options.message);
    return;
  } catch (reason) {
    console.info("Fon Web Notification unavailable, using Chromium API:", reason instanceof Error ? reason.message : String(reason));
  }
  try {
    const permission = await chrome.notifications.getPermissionLevel();
    if (permission === "denied") {
      await updateState({
        lastError: "Системные уведомления запрещены. Разрешите их для браузера в настройках macOS; карточка остаётся в popup",
      });
      return;
    }
    await chrome.notifications.create(id, options);
  } catch (reason) {
    const detail = reason instanceof Error ? reason.message : String(reason);
    console.error("Fon notification failed:", detail);
    await updateState({
      lastError: `Браузер не показал системное уведомление: ${detail}. Карточка остаётся в popup`,
    });
  }
}

async function testSystemNotification(channel: "chromium" | "web"): Promise<ExtensionState> {
  await stateReady;
  const title = "Фон — проверка уведомлений";
  const message = channel === "web"
    ? "Web Notifications API принял это локальное уведомление."
    : "Chromium API принял это локальное уведомление.";
  if (channel === "web") {
    await showWebNotification("fon:notification-web-test", title, message);
    return state;
  }
  const permission = await chrome.notifications.getPermissionLevel();
  if (permission === "denied") {
    throw new Error("Браузер сообщает, что уведомления запрещены. Проверьте разрешение для Dia в настройках macOS");
  }
  await chrome.notifications.create("fon:notification-test", {
    type: "basic",
    iconUrl: "assets/icon-128.png",
    title,
    message,
    contextMessage: "Если его не видно, проверьте Центр уведомлений и режим фокусирования macOS",
    silent: true,
    priority: 1,
  });
  return state;
}

function broadcast(): void {
  void chrome.runtime.sendMessage({ type: "state.changed", state }).catch(() => undefined);
}

async function updateState(patch: Partial<ExtensionState>, persist = true): Promise<void> {
  state = { ...state, ...patch };
  if (persist) await persistState();
  broadcast();
}

async function checkService(): Promise<void> {
  let response: Response;
  try {
    response = await fetch(HEALTH_URL, { signal: AbortSignal.timeout(1800) });
  } catch {
    throw new Error("Локальный сервис не запущен. Откройте Fon.app или выполните npm run dev в папке проекта");
  }
  if (!response.ok) throw new Error("Локальный сервис вернул ошибку health-check");
  const health = await response.json() as { status?: string };
  if (health.status !== "ok") throw new Error("Локальный сервис не готов");
}

async function ensureOffscreen(): Promise<void> {
  if (await chrome.offscreen.hasDocument()) return;
  await chrome.offscreen.createDocument({
    url: "offscreen/index.html",
    reasons: ["USER_MEDIA", "AUDIO_PLAYBACK"],
    justification: "Непрерывный захват аудио вкладки и управление громкостью мониторинга",
  });
}

async function startListening(tabId: number): Promise<ExtensionState> {
  await stateReady;
  if (state.phase === "listening" || state.phase === "starting") return state;
  assertConfiguredAuthToken();

  const tab = await chrome.tabs.get(tabId);
  if (!isCapturableUrl(tab.url)) {
    throw new Error("Выберите обычную HTTP/HTTPS-вкладку со встречей");
  }

  const sessionId = crypto.randomUUID();
  await clearAlertNotification(state.lastAlert?.episode_id);
  await updateState({
    phase: "starting",
    sessionId,
    tabId,
    windowId: tab.windowId,
    tabTitle: tab.title || "Вкладка созвона",
    tabUrl: tab.url,
    lastError: undefined,
    stats: undefined,
    asrReady: false,
    asrError: undefined,
    llmReady: false,
    microphoneEnabled: undefined,
    transcript: [],
    lastAlert: undefined,
    alertExpiresAt: undefined,
    alertHistory: [],
  });

  try {
    await checkService();
    await ensureOffscreen();
    const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tabId });
    const response = await chrome.runtime.sendMessage({
      type: "offscreen.start",
      payload: {
        sessionId,
        streamId,
        tab: { title: tab.title || "Вкладка созвона", url: tab.url },
        volume: state.monitorVolume,
        settings: state.settings,
      },
    }) as { ok?: boolean; error?: string };
    if (!response?.ok) throw new Error(response?.error || "Offscreen document не запустил захват");
    await updateState({ phase: "listening", lastError: undefined });
    return state;
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    await updateState({ phase: "error", lastError: message });
    await chrome.runtime.sendMessage({ type: "offscreen.stop", reason: "start_failed" })
      .catch(() => undefined);
    throw error;
  }
}

async function stopListening(reason = "user_stop"): Promise<ExtensionState> {
  await stateReady;
  const sessionId = state.sessionId;
  if (!sessionId) {
    await updateState({ phase: "idle", lastError: undefined });
    return state;
  }
  await updateState({ phase: "stopping" });
  await clearAlertNotification(state.lastAlert?.episode_id);
  await chrome.runtime.sendMessage({ type: "offscreen.stop", reason }).catch(() => undefined);
  await updateState({
    phase: "idle",
    lastSessionId: sessionId,
    sessionId: undefined,
    tabId: undefined,
    windowId: undefined,
    tabUrl: undefined,
    stats: undefined,
    asrReady: false,
    asrError: undefined,
    llmReady: false,
    microphoneEnabled: undefined,
    lastError: undefined,
  });
  return state;
}

async function focusMeeting(): Promise<ExtensionState> {
  await stateReady;
  if (!state.tabId) throw new Error("Вкладка активного созвона не найдена");
  await chrome.tabs.update(state.tabId, { active: true });
  if (state.windowId) await chrome.windows.update(state.windowId, { focused: true });
  await chrome.runtime.sendMessage({ type: "offscreen.volume", volume: 1 });
  await updateState({ monitorVolume: 1 });
  return state;
}

async function controlMeetingMicrophone(action: MicrophoneAction): Promise<ExtensionState> {
  await stateReady;
  if (action !== "status" && action !== "toggle") throw new Error("Неизвестное действие с микрофоном");
  if (!state.tabId) throw new Error("Сначала выберите вкладку созвона");
  // Пока переключение не подтверждено вкладкой, повторные клики и опросы игнорируются:
  // иначе быстрые нажатия читают промежуточное состояние и показывают неправду.
  if (state.microphonePending) return state;
  const tabId = state.tabId;
  if (action === "toggle") await updateState({ microphonePending: true }, false);
  let result;
  try {
    const injected = await chrome.scripting.executeScript({
      target: { tabId },
      func: meetingMicrophone,
      args: [action],
    });
    result = injected[0]?.result;
  } catch (reason) {
    const detail = reason instanceof Error ? reason.message : String(reason);
    throw new Error(`Браузер не разрешил управление микрофоном этой вкладки: ${detail}`);
  } finally {
    if (action === "toggle") state = { ...state, microphonePending: false };
  }
  if (!result?.found) {
    await updateState({ microphoneEnabled: undefined }, false);
    throw new Error("Кнопка микрофона не найдена на странице созвона. Управьте ею на вкладке встречи");
  }
  console.info("Fon microphone:", action, JSON.stringify(result));
  const unknownAfterToggle = action === "toggle" && result.enabled === undefined;
  await updateState({
    microphoneEnabled: result.enabled,
    ...(result.unconfirmed || unknownAfterToggle
      ? { lastError: `Созвон не подтвердил переключение микрофона (кнопка «${result.label ?? "?"}», найдено ${result.candidates ?? 0}) — проверьте вкладку` }
      : action === "toggle" && state.lastError?.startsWith("Созвон не подтвердил") ? { lastError: undefined } : {}),
  }, false);
  return state;
}

async function updateSettings(value: UserSettings): Promise<ExtensionState> {
  const settings = normalizeSettings(value);
  await chrome.runtime.sendMessage({ type: "offscreen.volume", volume: settings.monitorVolume })
    .catch(() => undefined);
  await updateState({ settings, monitorVolume: settings.monitorVolume });
  return state;
}

async function openDetails(section?: "details" | "settings"): Promise<ExtensionState> {
  const hash = section === "settings" ? "#settings" : "";
  await chrome.tabs.create({ url: chrome.runtime.getURL(`details/index.html${hash}`) });
  return state;
}

async function extendEpisode(episodeId: string): Promise<ExtensionState> {
  const currentAlert = state.lastAlert;
  if (
    !currentAlert
    || currentAlert.episode_id !== episodeId
    || currentAlert.state !== "listening"
  ) {
    throw new Error("Эпизод уже завершён — продлевать нечего");
  }
  const response = await chrome.runtime.sendMessage({
    type: "offscreen.command",
    command: "episode.extend",
    episodeId,
  }) as { ok?: boolean; error?: string } | undefined;
  if (!response?.ok) {
    throw new Error(response?.error || "Сервис не подтвердил отправку продления");
  }
  return state;
}

async function dismissEpisode(episodeId: string): Promise<ExtensionState> {
  if (state.lastAlert?.episode_id === episodeId) {
    await updateState({ lastAlert: undefined, alertExpiresAt: undefined });
  }
  await clearAlertNotification(episodeId);
  // Скрытие — локальное действие: оно не должно зависеть от доступности сервиса.
  await chrome.runtime.sendMessage({
    type: "offscreen.command",
    command: "episode.dismiss",
    episodeId,
  }).catch(() => undefined);
  return state;
}

async function handleServerEvent(event: Envelope): Promise<void> {
  await stateReady;
  if (event.session_id !== state.sessionId) return;

  if (event.type === "session.accepted") {
    await updateState({
      asrReady: Boolean(event.payload.asr_ready),
      asrError: undefined,
      llmReady: Boolean(event.payload.llm_ready),
    });
  } else if (event.type === "transcript.partial" || event.type === "transcript.final") {
    const segment = event.payload as unknown as TranscriptSegment;
    const transcript = [...state.transcript];
    const existing = transcript.findIndex((item) => item.segment_id === segment.segment_id);
    if (existing >= 0 && transcript[existing]!.revision > segment.revision) return;
    if (existing >= 0) transcript[existing] = segment;
    else transcript.push(segment);
    await updateState({ transcript: transcript.slice(-12) });
  } else if (event.type === "asr.status") {
    await updateState({
      asrReady: Boolean(event.payload.ready),
      asrError: event.payload.error ? String(event.payload.error) : undefined,
    });
  } else if (event.type === "session.stats") {
    // Запасной путь, если service worker засыпал и таймер истечения потерялся.
    if (state.lastAlert && state.alertExpiresAt && state.alertExpiresAt <= Date.now()) {
      await expireAlert(state.lastAlert.episode_id);
    }
    await updateState({ stats: event.payload as unknown as AudioStats }, false);
  } else if (event.type === "session.error") {
    await updateState({
      phase: "error",
      lastError: String(event.payload.message ?? "Ошибка локального сервиса"),
    });
  } else if (event.type === "session.ended") {
    await updateState({
      ...(state.phase === "error" ? {} : { phase: "idle" as const }),
      asrReady: false,
      llmReady: false,
    });
  } else if (["alert.preview", "alert.update", "alert.final"].includes(event.type)) {
    const alert = event.payload as unknown as ExtensionState["lastAlert"];
    if (!alert) return;
    const previousAlert = state.lastAlert;
    if (
      previousAlert
      && previousAlert.episode_id === alert.episode_id
      && previousAlert.revision > alert.revision
    ) return;
    const alertHistory = [...state.alertHistory];
    const historyIndex = alertHistory.findIndex((item) => item.episode_id === alert.episode_id);
    if (historyIndex >= 0) alertHistory[historyIndex] = alert;
    else alertHistory.push(alert);
    const sameEpisode = previousAlert?.episode_id === alert.episode_id;
    const alertExpiresAt = sameEpisode && state.alertExpiresAt
      ? state.alertExpiresAt
      : Date.now() + ALERT_LIFETIME_MS;
    await updateState({ lastAlert: alert, alertExpiresAt, alertHistory: alertHistory.slice(-30) });
    scheduleAlertExpiry();
    // Один стабильный ID на эпизод: LLM-выжимка обновляет карточку без нового пуша.
    await showAlertNotification(alert);
  } else if (event.type === "episode.ack" && event.payload.ok === false) {
    await updateState({
      lastError: event.payload.command === "episode.extend"
        ? "Сервис отклонил продление: эпизод уже завершён"
        : "Сервис не подтвердил действие с эпизодом",
    });
  } else if (event.type === "episode.closed") {
    const episodeId = String(event.payload.episode_id || "");
    await clearAlertNotification(episodeId);
    if (state.lastAlert?.episode_id === episodeId) {
      await updateState({ lastAlert: undefined, alertExpiresAt: undefined });
    }
  }
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message.type === "offscreen.event") {
    // События одной сессии обрабатываются по порядку, без гонок revision и истории.
    serverEventQueue = serverEventQueue
      .then(() => handleServerEvent(message.event as Envelope))
      .catch((reason: unknown) => {
        console.error("Fon server event failed:", reason);
      });
    return false;
  }
  if (message.type === "offscreen.failed") {
    void updateState({ phase: "error", lastError: message.message });
    void chrome.runtime.sendMessage({ type: "offscreen.stop", reason: "capture_failed" })
      .catch(() => undefined);
    return false;
  }

  const operation = async () => {
    await stateReady;
    switch (message.type) {
      case "session.start":
        return { ok: true, state: await startListening(message.tabId) };
      case "session.stop":
        return { ok: true, state: await stopListening() };
      case "session.getState":
        return { ok: true, state };
      case "meeting.focus":
        return { ok: true, state: await focusMeeting() };
      case "meeting.microphone":
        return { ok: true, state: await controlMeetingMicrophone(message.action as MicrophoneAction) };
      case "details.open":
        return { ok: true, state: await openDetails(message.section) };
      case "notification.test":
        return { ok: true, state: await testSystemNotification(message.channel === "web" ? "web" : "chromium") };
      case "session.forget": {
        if (state.sessionId === message.sessionId) {
          throw new Error("Нельзя очистить активную сессию: сначала остановите её");
        }
        if (state.lastSessionId === message.sessionId) {
          await updateState({
            lastSessionId: undefined,
            transcript: [],
            lastAlert: undefined,
            alertExpiresAt: undefined,
            alertHistory: [],
          });
        }
        return { ok: true, state };
      }
      case "settings.update":
        return { ok: true, state: await updateSettings(message.settings as UserSettings) };
      case "monitor.set": {
        const volume = normalizeVolume(Number(message.volume));
        await chrome.runtime.sendMessage({ type: "offscreen.volume", volume }).catch(() => undefined);
        await updateState({
          monitorVolume: volume,
          settings: { ...state.settings, monitorVolume: volume },
        });
        return { ok: true, state };
      }
      case "episode.extend":
        return { ok: true, state: await extendEpisode(message.episodeId) };
      case "topic.mute": {
        const currentAlert = state.lastAlert;
        if (!currentAlert || currentAlert.episode_id !== message.episodeId) {
          throw new Error("Эпизод уже завершён — тема недоступна для отключения");
        }
        const response = await chrome.runtime.sendMessage({
          type: "offscreen.command",
          command: "topic.mute",
          episodeId: message.episodeId,
        }) as { ok?: boolean; error?: string } | undefined;
        if (!response?.ok) {
          throw new Error(response?.error || "Сервис не подтвердил отключение темы");
        }
        return { ok: true, state };
      }
      case "episode.dismiss":
        return { ok: true, state: await dismissEpisode(message.episodeId) };
      default:
        return { ok: false, error: "Неизвестная команда расширения" };
    }
  };

  void operation().then(sendResponse).catch((error: unknown) => {
    sendResponse({ ok: false, error: error instanceof Error ? error.message : String(error) });
  });
  return true;
});

chrome.tabCapture.onStatusChanged.addListener((info) => {
  if (info.tabId !== state.tabId || !state.sessionId) return;
  if (info.status === "stopped" || info.status === "error") {
    void updateState({
      phase: "error",
      lastError: "Chrome остановил захват вкладки",
    });
  }
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (tabId !== state.tabId || !state.sessionId || !changeInfo.url) return;
  if (state.tabUrl && changeInfo.url !== state.tabUrl) {
    void updateState({
      phase: "error",
      lastError: "Вкладка созвона перешла на другой адрес",
    });
    void chrome.runtime.sendMessage({ type: "offscreen.stop", reason: "tab_navigated" })
      .catch(() => undefined);
  }
});

chrome.tabs.onRemoved.addListener((tabId) => {
  if (tabId !== state.tabId || !state.sessionId) return;
  void updateState({
    phase: "error",
    lastError: "Вкладка созвона была закрыта",
  });
  void chrome.runtime.sendMessage({ type: "offscreen.stop", reason: "tab_closed" })
    .catch(() => undefined);
});

async function openFromNotification(notificationId: string): Promise<void> {
  await stateReady;
  await clearAlertNotification(notificationEpisodeId(notificationId));
  try {
    await focusMeeting();
  } catch {
    await openDetails("details");
  }
}

globalThis.addEventListener("notificationclick", (rawEvent) => {
  const event = rawEvent as Event & {
    notification: WebNotificationLike;
    waitUntil?: (promise: Promise<void>) => void;
  };
  const notificationId = event.notification.data?.fonNotificationId || event.notification.tag;
  if (!notificationEpisodeId(notificationId)) return;
  event.notification.close();
  const operation = openFromNotification(notificationId);
  if (event.waitUntil) event.waitUntil(operation);
  else void operation;
});

chrome.notifications.onClicked.addListener((notificationId) => {
  if (notificationEpisodeId(notificationId)) void openFromNotification(notificationId);
});

chrome.notifications.onButtonClicked.addListener((notificationId, buttonIndex) => {
  const episodeId = notificationEpisodeId(notificationId);
  if (!episodeId) return;
  if (buttonIndex === 0) {
    void openFromNotification(notificationId);
    return;
  }
  void stateReady.then(async () => {
    const alert = state.lastAlert;
    if (alert?.episode_id === episodeId && alert.state === "listening" && alert.can_extend !== false) {
      await extendEpisode(episodeId).catch(async (error: unknown) => {
        await updateState({ lastError: error instanceof Error ? error.message : String(error) });
      });
    } else {
      await clearAlertNotification(episodeId);
      await openDetails("details");
    }
  });
});

chrome.notifications.onClosed.addListener((notificationId, byUser) => {
  const episodeId = notificationEpisodeId(notificationId);
  if (episodeId && byUser) void stateReady.then(() => dismissEpisode(episodeId));
});
