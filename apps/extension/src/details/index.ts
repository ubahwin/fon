import { AUTH_TOKEN, SERVICE_URL } from "../shared/config.js";
import { formatDuration, normalizeSettings } from "../shared/state.js";
import type { ExtensionState, UserSettings } from "../shared/types.js";

function element<T extends HTMLElement>(id: string): T {
  const result = document.getElementById(id);
  if (!result) throw new Error(`Missing details element #${id}`);
  return result as T;
}

const phase = element("phase");
const tabTitle = element("tab-title");
const sessionId = element("session-id");
const focus = element<HTMLButtonElement>("focus");
const stop = element<HTMLButtonElement>("stop");
const error = element("error");
const duration = element("duration");
const asr = element("asr");
const llm = element("llm");
const retention = element("retention");
const asrError = element("asr-error");
const historyActionStatus = element("history-action-status");
const transcriptList = element("transcript-list");
const transcriptEmpty = element("transcript-empty");
const transcriptCount = element("transcript-count");
const historyList = element("history-list");
const historyEmpty = element("history-empty");
const historyCount = element("history-count");
const exportButton = element<HTMLButtonElement>("export");
const deleteSessionButton = element<HTMLButtonElement>("delete-session");
const exportStatus = element("export-status");
const form = element<HTMLFormElement>("settings-form");
const settingsStatus = element("settings-status");
const notificationTest = element<HTMLButtonElement>("notification-test");
const notificationWebTest = element<HTMLButtonElement>("notification-web-test");
const notificationTestStatus = element("notification-test-status");
const defaultVolume = element<HTMLInputElement>("default-volume");
const defaultVolumeValue = element("default-volume-value");

let state: ExtensionState | undefined;
let settingsDirty = false;
const phaseLabels: Record<ExtensionState["phase"], string> = {
  idle: "Не слушает", starting: "Запуск…", listening: "Слушает", stopping: "Остановка…", error: "Ошибка",
};

function showError(reason: unknown): void {
  error.hidden = false;
  error.textContent = reason instanceof Error ? reason.message : String(reason);
}

async function send(message: Record<string, unknown>): Promise<ExtensionState> {
  const response = await chrome.runtime.sendMessage(message) as { ok: boolean; state?: ExtensionState; error?: string };
  if (!response.ok || !response.state) throw new Error(response.error || "Команда не выполнена");
  render(response.state);
  return response.state;
}

function fillForm(settings: UserSettings): void {
  (element<HTMLInputElement>("user-name")).value = settings.userName;
  (element<HTMLTextAreaElement>("strong-triggers")).value = settings.strongTriggers.join("\n");
  (element<HTMLTextAreaElement>("domain-triggers")).value = settings.domainTriggers.join("\n");
  (element<HTMLTextAreaElement>("asr-corrections")).value = settings.asrCorrections
    .map((item) => `${item.wrong} => ${item.correct}`).join("\n");
  defaultVolume.value = String(Math.round(settings.monitorVolume * 100));
  defaultVolumeValue.textContent = `${defaultVolume.value}%`;
  (element<HTMLInputElement>("strong-cooldown")).value = String(settings.strongCooldownSec);
  (element<HTMLInputElement>("domain-cooldown")).value = String(settings.domainCooldownSec);
  (element<HTMLInputElement>("episode-default")).value = String(settings.episodeDefaultSec);
  (element<HTMLInputElement>("episode-hard-cap")).value = String(settings.episodeHardCapSec);
  (element<HTMLInputElement>("save-transcript")).checked = settings.saveTranscript;
}

function render(next: ExtensionState): void {
  state = next;
  phase.textContent = phaseLabels[next.phase];
  phase.className = `badge ${next.phase === "listening" ? "active" : next.phase === "error" ? "error" : ""}`;
  tabTitle.textContent = next.tabTitle || "Созвон не выбран";
  sessionId.textContent = next.sessionId
    ? `Активная сессия: ${next.sessionId}`
    : next.lastSessionId ? `Последняя сессия: ${next.lastSessionId}` : "Сессия ещё не запускалась";
  focus.hidden = !next.tabId;
  stop.hidden = !(next.phase === "listening" || next.phase === "stopping");
  stop.disabled = next.phase === "stopping";
  error.hidden = !next.lastError;
  error.textContent = next.lastError || "";
  duration.textContent = formatDuration(next.stats?.audio_duration_ms ?? 0);
  asr.textContent = next.asrReady ? "Готов" : next.asrError ? "Ошибка" : next.phase === "starting" ? "Загружается" : "Не готов";
  llm.textContent = next.llmReady ? "Готова" : next.phase === "starting" ? "Загружается" : "Недоступна · дословный режим";
  retention.textContent = next.settings.saveTranscript ? "Сохраняется локально" : "Не сохраняется";
  retention.className = next.settings.saveTranscript ? "" : "warning";
  asrError.hidden = !next.asrError;
  asrError.textContent = next.asrError || "";
  const transcript = next.transcript ?? [];
  transcriptEmpty.hidden = transcript.length > 0;
  transcriptCount.textContent = String(transcript.length);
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

  const history = [...(next.alertHistory ?? [])].reverse();
  historyEmpty.hidden = history.length > 0;
  historyCount.textContent = String(history.length);
  historyList.replaceChildren(...history.map((alert) => {
    const item = document.createElement("article");
    item.className = "history-item";
    const title = document.createElement("h3");
    title.textContent = alert.title;
    const body = document.createElement("p");
    body.textContent = alert.question ? `Вопрос:\n${alert.question}` : alert.body || "Без текста";
    item.append(title, body);
    const context = [
      alert.recent_context ? `Сейчас обсуждали:\n${alert.recent_context}` : "",
      alert.meeting_context ? `О чём встреча:\n${alert.meeting_context}` : "",
      alert.suggested_clarifications?.length ? `Можно уточнить:\n• ${alert.suggested_clarifications.join("\n• ")}` : "",
    ].filter(Boolean).join("\n\n");
    if (context) {
      const contextElement = document.createElement("p");
      contextElement.className = "history-context";
      contextElement.textContent = context;
      item.append(contextElement);
    }
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = [
      alert.topic_key ? `Тема: ${alert.topic_key}` : "Прямое обращение",
      alert.state === "ready" ? "завершён" : "формируется",
      alert.summary_available ? "LLM-выжимка" : "дословно",
    ].join(" · ");
    item.append(meta);
    if (
      alert.episode_id === next.lastAlert?.episode_id
      && alert.episode_id
      && (alert.trigger?.kind === "domain" || alert.kind === "new_ios_topic")
    ) {
      const mute = document.createElement("button");
      mute.className = "secondary history-mute";
      mute.dataset.episodeId = alert.episode_id;
      mute.textContent = "Не уведомлять по теме 30 минут";
      item.append(mute);
    }
    return item;
  }));

  const exportableId = next.sessionId || next.lastSessionId;
  exportButton.disabled = !exportableId || !next.settings.saveTranscript;
  exportButton.title = !next.settings.saveTranscript
    ? "Сохранение транскрипта отключено в настройках"
    : exportableId ? "Скачать полный transcript.md" : "Сначала запустите сессию";
  deleteSessionButton.disabled = !exportableId || Boolean(next.sessionId) || !next.settings.saveTranscript;
  deleteSessionButton.title = next.sessionId
    ? "Сначала остановите активную сессию"
    : exportableId ? "Безвозвратно удалить JSONL, Markdown, TXT, события и debug WAV" : "Нет сохранённой сессии";
  if (!settingsDirty) fillForm(next.settings);
}

function lines(id: string): string[] {
  return element<HTMLTextAreaElement>(id).value.split(/\n|,/).map((item) => item.trim()).filter(Boolean);
}

function readSettings(): UserSettings {
  const corrections = element<HTMLTextAreaElement>("asr-corrections").value.split("\n").map((line, index) => {
    if (!line.trim()) return null;
    const match = line.match(/^(.+?)\s*=>\s*(.+)$/);
    if (!match) throw new Error(`ASR-замена №${index + 1}: используйте формат «ошибка => исправление»`);
    return { wrong: match[1]!.trim(), correct: match[2]!.trim() };
  }).filter((item): item is { wrong: string; correct: string } => item !== null);
  return normalizeSettings({
    userName: element<HTMLInputElement>("user-name").value,
    strongTriggers: lines("strong-triggers"),
    domainTriggers: lines("domain-triggers"),
    asrCorrections: corrections,
    monitorVolume: Number(defaultVolume.value) / 100,
    strongCooldownSec: Number(element<HTMLInputElement>("strong-cooldown").value),
    domainCooldownSec: Number(element<HTMLInputElement>("domain-cooldown").value),
    episodeDefaultSec: Number(element<HTMLInputElement>("episode-default").value),
    episodeHardCapSec: Number(element<HTMLInputElement>("episode-hard-cap").value),
    saveTranscript: element<HTMLInputElement>("save-transcript").checked,
  });
}

focus.addEventListener("click", () => void send({ type: "meeting.focus" }).catch(showError));
stop.addEventListener("click", () => void send({ type: "session.stop" }).catch(showError));
historyList.addEventListener("click", (event) => {
  const button = (event.target as HTMLElement).closest<HTMLButtonElement>(".history-mute");
  const episodeId = button?.dataset.episodeId;
  if (!button || !episodeId) return;
  button.disabled = true;
  historyActionStatus.hidden = false;
  historyActionStatus.textContent = "Отключаю уведомления по теме…";
  void send({ type: "topic.mute", episodeId })
    .then(() => { historyActionStatus.textContent = "Тема отключена на 30 минут · прямые обращения сохранятся"; })
    .catch((reason: unknown) => {
      button.disabled = false;
      showError(reason);
    });
});

function runNotificationTest(channel: "chromium" | "web"): void {
  const button = channel === "web" ? notificationWebTest : notificationTest;
  const apiName = channel === "web" ? "Web Notifications API" : "Chromium API";
  button.disabled = true;
  notificationTestStatus.hidden = false;
  notificationTestStatus.textContent = `Отправляю через ${apiName}…`;
  void send({ type: "notification.test", channel })
    .then(() => {
      notificationTestStatus.textContent = `${apiName} принял уведомление. Если баннера нет, проверьте разрешение для Dia и «Не беспокоить» в macOS, затем попробуйте другой канал.`;
    })
    .catch((reason: unknown) => {
      const message = reason instanceof Error ? reason.message : String(reason);
      notificationTestStatus.textContent = message;
      showError(reason);
    })
    .finally(() => { button.disabled = false; });
}

notificationTest.addEventListener("click", () => runNotificationTest("chromium"));
notificationWebTest.addEventListener("click", () => runNotificationTest("web"));

defaultVolume.addEventListener("input", () => { defaultVolumeValue.textContent = `${defaultVolume.value}%`; });
form.addEventListener("input", () => { settingsDirty = true; });
form.addEventListener("submit", (event) => {
  event.preventDefault();
  try {
    const settings = readSettings();
    void send({ type: "settings.update", settings }).then(() => {
      settingsDirty = false;
      fillForm(settings);
      settingsStatus.hidden = false;
      settingsStatus.textContent = "Сохранено. Новые правила применятся при следующем запуске прослушивания.";
    }).catch(showError);
  } catch (reason) {
    showError(reason);
  }
});

exportButton.addEventListener("click", () => {
  void (async () => {
    const id = state?.sessionId || state?.lastSessionId;
    if (!id) throw new Error("Нет сессии для экспорта");
    exportButton.disabled = true;
    exportStatus.hidden = false;
    exportStatus.textContent = "Получаю полный файл…";
    const response = await fetch(`${SERVICE_URL}/sessions/${encodeURIComponent(id)}/transcript?format=md`, {
      headers: { "X-Fon-Token": AUTH_TOKEN },
    });
    if (!response.ok) {
      const body = await response.json().catch(() => undefined) as { detail?: string } | undefined;
      throw new Error(body?.detail || "Не удалось получить транскрипт");
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `fon-${id}.md`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    exportStatus.textContent = "Markdown скачан";
  })().catch(showError).finally(() => { if (state) render(state); });
});

deleteSessionButton.addEventListener("click", () => {
  void (async () => {
    const id = state?.lastSessionId;
    if (!id || state?.sessionId) throw new Error("Сначала остановите активную сессию");
    if (!window.confirm("Безвозвратно удалить все файлы этой сессии, включая транскрипт и события?")) return;
    deleteSessionButton.disabled = true;
    exportStatus.hidden = false;
    exportStatus.textContent = "Удаляю локальные данные…";
    const response = await fetch(`${SERVICE_URL}/sessions/${encodeURIComponent(id)}`, {
      method: "DELETE",
      headers: { "X-Fon-Token": AUTH_TOKEN },
    });
    if (!response.ok) {
      const body = await response.json().catch(() => undefined) as { detail?: string } | undefined;
      throw new Error(body?.detail || "Не удалось удалить сессию");
    }
    await send({ type: "session.forget", sessionId: id });
    exportStatus.textContent = "Данные сессии удалены";
  })().catch((reason: unknown) => {
    exportStatus.hidden = false;
    exportStatus.textContent = reason instanceof Error ? reason.message : String(reason);
  }).finally(() => { if (state) render(state); });
});

chrome.runtime.onMessage.addListener((message) => {
  if (message.type === "state.changed") render(message.state as ExtensionState);
});

void send({ type: "session.getState" }).catch(showError);
