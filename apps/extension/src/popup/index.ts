import { ALERT_LIFETIME_MS } from "../shared/config.js";
import { formatBytes, formatDuration } from "../shared/state.js";
import type { ExtensionState } from "../shared/types.js";

function element<T extends HTMLElement>(id: string): T {
  const result = document.getElementById(id);
  if (!result) throw new Error(`Missing popup element #${id}`);
  return result as T;
}

const phase = element("phase");
const tabTitle = element("tab-title");
const start = element<HTMLButtonElement>("start");
const stop = element<HTMLButtonElement>("stop");
const focus = element<HTMLButtonElement>("focus");
const micToggle = element<HTMLButtonElement>("mic-toggle");
const micLabel = element("mic-label");
const settings = element<HTMLButtonElement>("settings");
const error = element("error");
const volume = element<HTMLInputElement>("volume");
const volumeValue = element("volume-value");
const duration = element("duration");
const received = element("received");
const asr = element("asr");
const llm = element("llm");
const retentionItem = element("retention-item");
const asrError = element("asr-error");
const transcriptEmpty = element("transcript-empty");
const transcriptList = element("transcript-list");
const alertPlaceholder = element("alert-placeholder");
const alertCard = element("alert");
const alertState = element("alert-state");
const alertTitle = element("alert-title");
const alertBody = element("alert-body");
const alertContext = element("alert-context");
const alertClarifications = element("alert-clarifications");
const alertMeta = element("alert-meta");
const alertExtend = element<HTMLButtonElement>("alert-extend");
const alertDismiss = element<HTMLButtonElement>("alert-dismiss");
const alertActionStatus = element("alert-action-status");

const phaseLabels: Record<ExtensionState["phase"], string> = {
  idle: "Не слушает",
  starting: "Запуск…",
  listening: "Слушает",
  stopping: "Остановка…",
  error: "Ошибка",
};

function sameText(left: string | null | undefined, right: string | null | undefined): boolean {
  const normalize = (value: string | null | undefined) => (value ?? "")
    .toLocaleLowerCase("ru")
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
  return Boolean(normalize(left)) && normalize(left) === normalize(right);
}

function contextBlock(label: string, text: string): Node[] {
  const heading = document.createElement("strong");
  heading.textContent = label;
  return [heading, document.createTextNode(`\n${text}`)];
}

let alertExpiryTimer: number | undefined;

function renderAlert(state: ExtensionState): void {
  if (alertExpiryTimer !== undefined) clearTimeout(alertExpiryTimer);
  alertExpiryTimer = undefined;
  const expired = state.alertExpiresAt !== undefined && state.alertExpiresAt <= Date.now();
  const alert = expired ? undefined : state.lastAlert;
  alertPlaceholder.hidden = Boolean(alert);
  alertCard.hidden = !alert;
  if (!alert) {
    alertCard.dataset.episodeId = "";
    return;
  }
  // Popup может остаться открытым, когда background уже уснул: скрываем карточку сами.
  const expiresAt = state.alertExpiresAt ?? Date.now() + ALERT_LIFETIME_MS;
  alertExpiryTimer = window.setTimeout(() => render(state), Math.max(0, expiresAt - Date.now()) + 50);
  const episodeId = alert.episode_id || "";
  if (alertCard.dataset.episodeId !== episodeId) {
    alertActionStatus.hidden = true;
    alertActionStatus.textContent = "";
    alertExtend.disabled = false;
  }
  alertCard.dataset.episodeId = episodeId;
  alertState.textContent = alert.state === "listening"
    ? `слушаю продолжение${alert.remaining_ms !== undefined ? ` · ${Math.ceil(alert.remaining_ms / 1000)} с` : ""}`
    : "эпизод завершён";
  // Заголовок не должен дублировать вопрос дословно.
  alertTitle.textContent = alert.question && sameText(alert.title, alert.question)
    ? alert.kind === "direct_question" ? "Вопрос к вам" : "Обращение к вам"
    : alert.title;
  alertBody.textContent = alert.question
    ? `Что спросили:\n${alert.question}`
    : alert.body || "Слушаю продолжение…";
  const recent = alert.recent_context && !sameText(alert.recent_context, alert.question)
    ? alert.recent_context
    : "";
  const blocks = [
    recent ? contextBlock("Что обсуждали:", recent) : [],
    alert.meeting_context ? contextBlock("О чём встреча:", alert.meeting_context) : [],
  ].filter((block) => block.length > 0);
  alertContext.hidden = blocks.length === 0;
  alertContext.replaceChildren(...blocks.flatMap((block, index) => (
    index === 0 ? block : [document.createTextNode("\n\n"), ...block]
  )));
  const clarifications = alert.suggested_clarifications ?? [];
  alertClarifications.hidden = clarifications.length === 0;
  alertClarifications.textContent = clarifications.length
    ? `Можно уточнить:\n• ${clarifications.join("\n• ")}`
    : "";
  const note = alert.summary_available ? "" : alert.fallback_note || "Дословный контекст";
  alertMeta.hidden = !note;
  alertMeta.textContent = note;
  alertExtend.hidden = alert.state !== "listening" || alert.can_extend === false;
}

function renderMicrophone(state: ExtensionState): void {
  micToggle.hidden = !state.tabId;
  const micState = state.microphonePending
    ? "pending"
    : state.microphoneEnabled === undefined ? "unknown" : state.microphoneEnabled ? "on" : "off";
  micToggle.dataset.state = micState;
  micToggle.disabled = micState === "pending";
  micToggle.setAttribute("aria-pressed", String(state.microphoneEnabled === true));
  micToggle.setAttribute("aria-busy", String(micState === "pending"));
  const labels = { pending: "…", unknown: "Микрофон", on: "Включён", off: "Выключен" };
  micLabel.textContent = labels[micState];
  micToggle.title = micState === "pending"
    ? "Жду подтверждения от вкладки созвона"
    : micState === "on" ? "Микрофон включён — нажмите, чтобы выключить"
      : micState === "off" ? "Микрофон выключен — нажмите, чтобы включить"
        : "Переключить микрофон на вкладке созвона";
}

function render(state: ExtensionState): void {
  phase.textContent = phaseLabels[state.phase];
  phase.className = `badge ${state.phase === "listening" ? "active" : state.phase === "error" ? "error" : ""}`;
  tabTitle.textContent = state.tabTitle || "Выберите вкладку со встречей";

  const active = state.phase === "listening" || state.phase === "stopping";
  const busy = state.phase === "starting" || state.phase === "stopping";
  start.hidden = active;
  stop.hidden = !active;
  focus.hidden = !state.tabId;
  renderMicrophone(state);
  start.disabled = busy;
  stop.disabled = busy;
  start.textContent = state.phase === "starting" ? "Запускаем…" : "Слушать эту вкладку";

  error.hidden = !state.lastError;
  error.textContent = state.lastError || "";
  volume.value = String(Math.round(state.monitorVolume * 100));
  volumeValue.textContent = `${volume.value}%`;
  duration.textContent = formatDuration(state.stats?.audio_duration_ms ?? 0);
  received.textContent = formatBytes(state.stats?.bytes_received ?? 0);
  const modelsLoading = state.phase === "starting";
  asr.textContent = state.asrReady ? "Готов" : state.asrError ? "Ошибка" : modelsLoading ? "Загружается" : "Не готов";
  asr.title = state.asrError || "";
  asrError.hidden = !state.asrError;
  asrError.textContent = state.asrError || "";
  llm.textContent = state.llmReady ? "Готова" : modelsLoading ? "Загружается" : "Недоступна · дословный режим";
  retentionItem.hidden = state.settings?.saveTranscript !== false;

  const transcript = state.transcript ?? [];
  transcriptEmpty.hidden = transcript.length > 0;
  transcriptList.replaceChildren(...transcript.map((segment) => {
    const item = document.createElement("li");
    item.className = segment.is_final === false ? "partial" : "final";
    const time = document.createElement("time");
    time.textContent = formatDuration(segment.start_ms);
    const text = document.createElement("span");
    text.textContent = segment.text;
    item.append(time, text);
    return item;
  }));
  transcriptList.scrollTop = transcriptList.scrollHeight;
  renderAlert(state);
}

async function activeTabId(): Promise<number> {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) throw new Error("Не удалось определить активную вкладку");
  return tab.id;
}

async function send(message: Record<string, unknown>): Promise<ExtensionState> {
  const response = await chrome.runtime.sendMessage(message) as {
    ok: boolean;
    state?: ExtensionState;
    error?: string;
  };
  if (!response.ok || !response.state) throw new Error(response.error || "Команда не выполнена");
  render(response.state);
  return response.state;
}

start.addEventListener("click", () => {
  void activeTabId()
    .then((tabId) => send({ type: "session.start", tabId }))
    .then((state) => send({ type: "meeting.microphone", action: "status" }).catch(() => state))
    .catch((reason: unknown) => {
      error.hidden = false;
      error.textContent = reason instanceof Error ? reason.message : String(reason);
    });
});

stop.addEventListener("click", () => {
  void send({ type: "session.stop" }).catch((reason: unknown) => {
    error.hidden = false;
    error.textContent = reason instanceof Error ? reason.message : String(reason);
  });
});

focus.addEventListener("click", () => {
  void send({ type: "meeting.focus" }).catch(() => undefined);
});

micToggle.addEventListener("click", () => {
  if (micToggle.dataset.state === "pending") return;
  // Мгновенная обратная связь; итоговое состояние придёт только после подтверждения вкладки.
  micToggle.dataset.state = "pending";
  micToggle.disabled = true;
  micLabel.textContent = "…";
  void send({ type: "meeting.microphone", action: "toggle" })
    .catch((reason: unknown) => {
      error.hidden = false;
      error.textContent = reason instanceof Error ? reason.message : String(reason);
      return send({ type: "session.getState" });
    })
    .catch(() => undefined);
});

// Пользователь может переключить микрофон прямо в созвоне: периодически сверяемся с вкладкой.
setInterval(() => {
  if (document.hidden || micToggle.hidden || micToggle.dataset.state === "pending") return;
  void send({ type: "meeting.microphone", action: "status" }).catch(() => undefined);
}, 2500);

settings.addEventListener("click", () => {
  void send({ type: "details.open", section: "settings" }).catch(() => undefined);
});

alertExtend.addEventListener("click", () => {
  const episodeId = alertCard.dataset.episodeId;
  if (!episodeId) return;
  alertExtend.disabled = true;
  alertActionStatus.hidden = false;
  alertActionStatus.textContent = "Отправляю продление…";
  void send({ type: "episode.extend", episodeId })
    .then(() => { alertActionStatus.textContent = "Продление отправлено"; })
    .catch((reason: unknown) => {
      alertActionStatus.textContent = reason instanceof Error ? reason.message : String(reason);
    })
    .finally(() => { alertExtend.disabled = false; });
});

alertDismiss.addEventListener("click", () => {
  const episodeId = alertCard.dataset.episodeId;
  if (!episodeId) return;
  alertCard.hidden = true;
  alertPlaceholder.hidden = false;
  void send({ type: "episode.dismiss", episodeId }).catch((reason: unknown) => {
    error.hidden = false;
    error.textContent = reason instanceof Error ? reason.message : String(reason);
  });
});

let volumeFrame: number | undefined;
volume.addEventListener("input", () => {
  volumeValue.textContent = `${volume.value}%`;
  if (volumeFrame !== undefined) cancelAnimationFrame(volumeFrame);
  volumeFrame = requestAnimationFrame(() => {
    void send({ type: "monitor.set", volume: Number(volume.value) / 100 }).catch(() => undefined);
  });
});

chrome.runtime.onMessage.addListener((message) => {
  if (message.type === "state.changed") render(message.state as ExtensionState);
});

void send({ type: "session.getState" })
  .then((state) => state.tabId
    ? send({ type: "meeting.microphone", action: "status" }).catch(() => state)
    : state)
  .catch((reason: unknown) => {
    error.hidden = false;
    error.textContent = reason instanceof Error ? reason.message : String(reason);
  });
