import { describe, expect, it } from "vitest";
import { createStartMessage } from "../src/shared/protocol.js";
import { assertConfiguredAuthToken } from "../src/shared/config.js";
import { defaultSettings } from "../src/shared/state.js";

describe("конфигурация триггеров расширения", () => {
  it("отправляет все поддерживаемые формы имени, включая ASR-варианты", () => {
    const message = createStartMessage(
      crypto.randomUUID(),
      48000,
      { title: "Тестовый созвон", url: "https://meet.example/call" },
    );

    expect(message.payload.triggers.strong).toEqual([
      "Ваня", "Вань", "Ванёк", "Вонёк", "Ване", "Ваню", "Вдовин",
    ]);
  });

  it("передаёт пользовательские настройки и retention в сервис", () => {
    const settings = defaultSettings();
    settings.userName = "Иван Тест";
    settings.strongTriggers = ["Иванушка"];
    settings.domainTriggers = ["Android"];
    settings.asrCorrections = [{ wrong: "поллинг", correct: "polling" }];
    settings.strongCooldownSec = 15;
    settings.saveTranscript = false;
    const message = createStartMessage(crypto.randomUUID(), 48000, { title: "Созвон" }, settings);
    expect(message.payload.triggers).toMatchObject({
      user_name: "Иван Тест",
      strong: ["Иванушка"],
      domain: ["Android"],
      asr_corrections: [{ wrong: "поллинг", correct: "polling" }],
      strong_cooldown_sec: 15,
    });
    expect(message.payload.retention.save_transcript).toBe(false);
  });

  it("объясняет установку вместо непонятной ошибки токена из ZIP", () => {
    expect(() => assertConfiguredAuthToken()).toThrow(/ZIP.*Install Fon\.command/);
    expect(() => assertConfiguredAuthToken("настроенный-токен")).not.toThrow();
  });
});
