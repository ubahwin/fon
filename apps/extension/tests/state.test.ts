import { describe, expect, it } from "vitest";
import { defaultSettings, formatBytes, formatDuration, isCapturableUrl, normalizeSettings, normalizeVolume } from "../src/shared/state";

describe("extension state helpers", () => {
  it("clamps monitor volume without affecting capture data", () => {
    expect(normalizeVolume(-0.2)).toBe(0);
    expect(normalizeVolume(0.35)).toBe(0.35);
    expect(normalizeVolume(2)).toBe(1);
    expect(normalizeVolume(Number.NaN)).toBe(0);
  });

  it("allows only browser pages for tab capture", () => {
    expect(isCapturableUrl("https://telemost.yandex.ru/call")).toBe(true);
    expect(isCapturableUrl("http://localhost:8000/call")).toBe(true);
    expect(isCapturableUrl("chrome://extensions")).toBe(false);
    expect(isCapturableUrl(undefined)).toBe(false);
  });

  it("formats stream diagnostics", () => {
    expect(formatBytes(32000)).toBe("31.3 КБ");
    expect(formatDuration(65_000)).toBe("1:05");
    expect(formatDuration(3_661_000)).toBe("1:01:01");
  });

  it("normalizes persisted settings without sharing mutable defaults", () => {
    const settings = normalizeSettings({
      userName: "  Иван  ",
      strongTriggers: ["Вань", "Вань", " "],
      monitorVolume: 4,
      episodeDefaultSec: -2,
      saveTranscript: false,
    });
    expect(settings.userName).toBe("Иван");
    expect(settings.strongTriggers).toEqual(["Вань"]);
    expect(settings.monitorVolume).toBe(1);
    expect(settings.episodeDefaultSec).toBe(3);
    expect(settings.saveTranscript).toBe(false);
    const first = defaultSettings();
    first.strongTriggers.push("Новое");
    expect(defaultSettings().strongTriggers).not.toContain("Новое");
  });
});
