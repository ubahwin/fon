import type { AsrCorrection, ExtensionState, UserSettings } from "./types.js";

export function defaultSettings(): UserSettings {
  return {
    userName: "Иван",
    strongTriggers: ["Ваня", "Вань", "Ванёк", "Вонёк", "Ване", "Ваню", "Вдовин"],
    domainTriggers: ["iOS", "айос", "ай оэс"],
    asrCorrections: [
      { wrong: "айос", correct: "iOS" },
      { wrong: "ай ос", correct: "iOS" },
      { wrong: "ай оэс", correct: "iOS" },
    ],
    monitorVolume: 0,
    strongCooldownSec: 10,
    domainCooldownSec: 60,
    episodeDefaultSec: 12,
    episodeHardCapSec: 20,
    saveTranscript: true,
  };
}

function cleanStrings(value: unknown, fallback: string[]): string[] {
  if (!Array.isArray(value)) return [...fallback];
  return [...new Set(value.map((item) => String(item).trim()).filter(Boolean))].slice(0, 50);
}

function cleanCorrections(value: unknown, fallback: AsrCorrection[]): AsrCorrection[] {
  if (!Array.isArray(value)) return fallback.map((item) => ({ ...item }));
  return value.flatMap((item) => {
    if (!item || typeof item !== "object") return [];
    const pair = item as Partial<AsrCorrection>;
    const wrong = String(pair.wrong ?? "").trim();
    const correct = String(pair.correct ?? "").trim();
    return wrong && correct && wrong !== correct ? [{ wrong, correct }] : [];
  }).slice(0, 50);
}

function cleanNumber(value: unknown, fallback: number, minimum: number, maximum: number): number {
  const number = Number(value);
  return Number.isFinite(number) ? Math.min(maximum, Math.max(minimum, Math.round(number))) : fallback;
}

export function normalizeSettings(value?: Partial<UserSettings>): UserSettings {
  const defaults = defaultSettings();
  return {
    userName: String(value?.userName ?? defaults.userName).trim().slice(0, 80) || defaults.userName,
    strongTriggers: cleanStrings(value?.strongTriggers, defaults.strongTriggers),
    domainTriggers: cleanStrings(value?.domainTriggers, defaults.domainTriggers),
    asrCorrections: cleanCorrections(value?.asrCorrections, defaults.asrCorrections),
    monitorVolume: normalizeVolume(Number(value?.monitorVolume ?? defaults.monitorVolume)),
    strongCooldownSec: cleanNumber(value?.strongCooldownSec, defaults.strongCooldownSec, 0, 3600),
    domainCooldownSec: cleanNumber(value?.domainCooldownSec, defaults.domainCooldownSec, 0, 3600),
    episodeDefaultSec: cleanNumber(value?.episodeDefaultSec, defaults.episodeDefaultSec, 3, 120),
    episodeHardCapSec: cleanNumber(value?.episodeHardCapSec, defaults.episodeHardCapSec, 5, 300),
    saveTranscript: value?.saveTranscript === undefined ? defaults.saveTranscript : Boolean(value.saveTranscript),
  };
}

export function initialState(): ExtensionState {
  const settings = defaultSettings();
  return {
    phase: "idle",
    monitorVolume: settings.monitorVolume,
    asrReady: false,
    llmReady: false,
    transcript: [],
    alertHistory: [],
    settings,
  };
}

export function normalizeVolume(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(1, Math.max(0, value));
}

export function isCapturableUrl(url: string | undefined): boolean {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "0 Б";
  if (bytes < 1024) return `${Math.round(bytes)} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
}

export function formatDuration(milliseconds: number): string {
  const seconds = Math.max(0, Math.floor(milliseconds / 1000));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  return hours > 0
    ? `${hours}:${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`
    : `${minutes}:${String(rest).padStart(2, "0")}`;
}
