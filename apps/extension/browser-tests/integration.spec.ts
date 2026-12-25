import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

const manifest = JSON.parse(readFileSync(new URL("../manifest.json", import.meta.url), "utf8"));

async function openHarness(page: Page): Promise<void> {
  await page.goto("/");
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug?.readyComponents.size)).toBe(4);
}

async function state(page: Page): Promise<any> {
  return page.evaluate(() => (window as any).FonDebug.getState());
}

async function entries(page: Page): Promise<any[]> {
  return page.evaluate(() => (window as any).FonDebug.entries);
}

test("popup → background → offscreen → PCM: полный поток при нулевой громкости", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.getByRole("button", { name: "Слушать эту вкладку" }).click();

  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.getPcmStats().count)).toBeGreaterThanOrEqual(3);
  expect((await state(page)).phase).toBe("listening");
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  await expect(popup.locator("#volume-value")).toHaveText("0%");
  const popupLayout = await page.locator("#popup-frame").evaluate((frame) => {
    const doc = (frame as HTMLIFrameElement).contentDocument!;
    return {
      width: doc.documentElement.scrollWidth,
      height: doc.documentElement.scrollHeight,
      viewportWidth: doc.documentElement.clientWidth,
      viewportHeight: doc.documentElement.clientHeight,
      transcriptOverflow: getComputedStyle(doc.querySelector("#transcript-list")!).overflowY,
      detailsButtons: doc.querySelectorAll("#details").length,
      version: doc.querySelector("header .version")!.textContent,
      footers: doc.querySelectorAll("footer").length,
      micBox: (() => {
        const mic = doc.querySelector("#mic-toggle")!.getBoundingClientRect();
        return { width: mic.width, height: mic.height };
      })(),
      controlsOverlap: (() => {
        const focus = doc.querySelector("#focus")!.getBoundingClientRect();
        const volume = doc.querySelector(".volume-block")!.getBoundingClientRect();
        return focus.left < volume.right && focus.right > volume.left && focus.top < volume.bottom && focus.bottom > volume.top;
      })(),
    };
  });
  expect(popupLayout.width).toBeLessThanOrEqual(popupLayout.viewportWidth);
  expect(popupLayout.height).toBeLessThanOrEqual(popupLayout.viewportHeight);
  expect(popupLayout.transcriptOverflow).toBe("auto");
  expect(popupLayout.controlsOverlap).toBe(false);
  expect(popupLayout.detailsButtons).toBe(0);
  expect(popupLayout.version).toBe(`v${manifest.version}`);
  expect(popupLayout.footers).toBe(0);
  expect(popupLayout.micBox.width).toBe(popupLayout.micBox.height);
  await expect(popup.locator("#alert")).toBeHidden();
  await expect(popup.locator("#alert-placeholder")).toBeVisible();

  const log = await entries(page);
  const startEntry = log.find((entry) => entry.action.includes("session.start") && entry.source === "offscreen");
  const acceptedEntry = log.find((entry) => entry.action.includes("component.ready") === false && entry.data.includes('"session.accepted"'));
  const firstPcm = log.findIndex((entry) => entry.action === "pcm");
  expect(startEntry).toBeDefined();
  expect(firstPcm).toBeGreaterThan(log.indexOf(startEntry));
  expect(firstPcm).toBeGreaterThan(log.indexOf(acceptedEntry));
  const startMessage = JSON.parse(startEntry.data);
  const expectedBytes = startMessage.payload.audio.sample_rate * 0.25 * 2;
  const pcmFrames = log.filter((entry) => entry.action === "pcm").map((entry) => JSON.parse(entry.data));
  expect(pcmFrames.length).toBeGreaterThanOrEqual(3);
  expect(pcmFrames.every((frame: any) => frame.bytes === expectedBytes)).toBe(true);
  expect(pcmFrames.every((frame: any) => frame.rms > 0)).toBe(true);

  await popup.locator("#stop").click();
  await expect.poll(async () => (await state(page)).phase).toBe("idle");
  expect((await entries(page)).some((entry) => entry.data.includes('"session.stop"'))).toBe(true);
  expect(pageErrors).toEqual([]);
});

test("громкость и возврат к вкладке проходят через background, PCM продолжается", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.getPcmStats().count)).toBeGreaterThan(1);
  const before = await page.evaluate(() => (window as any).FonDebug.getPcmStats().count);

  await popup.locator("#volume").fill("35");
  await expect.poll(async () => (await state(page)).monitorVolume).toBe(0.35);
  await popup.locator("#focus").click();
  await expect.poll(async () => (await state(page)).monitorVolume).toBe(1);
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.getPcmStats().count)).toBeGreaterThan(before + 1);

  const log = await entries(page);
  expect(log.some((entry) => entry.action.includes("chrome.tabs.update") && entry.data.includes('"active": true'))).toBe(true);
  expect(log.some((entry) => entry.action.includes("chrome.windows.update") && entry.data.includes('"focused": true'))).toBe(true);
  expect(log.some((entry) => entry.action.includes("offscreen.volume"))).toBe(true);
});

test("кнопка микрофона управляет выбранной вкладкой без возврата на неё", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  await expect(popup.locator("#mic-toggle")).toHaveAttribute("data-state", "on");
  await popup.locator("#mic-toggle").click();
  await expect(popup.locator("#mic-toggle")).toHaveAttribute("data-state", "off");
  await expect(popup.locator("#mic-label")).toHaveText("Выключен");
  await expect(popup.locator("#mic-toggle")).toHaveAttribute("aria-pressed", "false");
  const log = await entries(page);
  expect(log.some((entry) => entry.action.includes("chrome.scripting.executeScript") && entry.data.includes('"toggle"'))).toBe(true);
  expect(log.filter((entry) => entry.action.includes("chrome.tabs.update") && entry.data.includes('"active": true'))).toHaveLength(0);
});

test("offscreen можно запустить отдельно и получить настоящие PCM-кадры", async ({ page }) => {
  await openHarness(page);
  await page.locator("#offscreen-start").click();
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.getPcmStats().count)).toBeGreaterThanOrEqual(2);
  await page.locator("#offscreen-volume").click();
  await page.locator("#offscreen-status").click();
  await expect.poll(async () => (await entries(page)).some((entry) => entry.action.includes("ответ offscreen.status") && entry.data.includes('"accepted": true'))).toBe(true);
  await page.locator("#offscreen-stop").click();
  await expect.poll(async () => (await entries(page)).some((entry) => entry.action.includes("ответ offscreen.stop") && entry.data.includes('"ok": true'))).toBe(true);
});

test("partial и final обновляют одну фразу в настоящем popup", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  await page.evaluate(() => (window as any).FonDebug.serverEmit("transcript.partial", {
    segment_id: "seg_000001", start_ms: 0, end_ms: 1000,
    text: "Ваня, айос", revision: 1, is_final: false,
  }));
  await expect(popup.locator("#transcript-list li")).toHaveCount(1);
  await expect(popup.locator("#transcript-list li")).toHaveClass("partial");
  await page.evaluate(() => (window as any).FonDebug.serverEmit("transcript.final", {
    segment_id: "seg_000001", start_ms: 0, end_ms: 1400,
    text: "Ваня, iOS готов", revision: 2, is_final: true,
  }));
  await expect(popup.locator("#transcript-list li")).toHaveCount(1);
  await expect(popup.locator("#transcript-list li")).toHaveClass("final");
  await expect(popup.locator("#transcript-list")).toContainText("Ваня, iOS готов");
  expect((await state(page)).transcript[0].revision).toBe(2);
});

test("системное уведомление и popup-карточка поддерживают revision и действия", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  await page.evaluate(() => (window as any).FonDebug.serverEmit("alert.preview", {
    episode_id: "episode_000001", title: "Вас упомянули: Вань",
    body: "Вань, можешь подсказать?", state: "listening", revision: 1,
    sound: true, can_extend: true,
    trigger: { kind: "strong", matched_text: "Вань", audio_time_ms: 86000 },
    fallback_note: "Дословный контекст",
  }));
  await expect(popup.locator("#alert")).toBeVisible();
  await expect(popup.locator("#alert-title")).toHaveText("Вас упомянули: Вань");
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.components.get("background").__fonWebNotifications.length)).toBe(1);
  const notificationId = "fon:episode:episode_000001";
  let notification = await page.evaluate(() => (window as any).FonDebug.components.get("background").__fonWebNotifications[0]);
  expect(notification.tag).toBe(notificationId);
  expect(notification.options.requireInteraction).toBeUndefined();
  expect(notification.options.buttons).toBeUndefined();
  expect(notification.options.body).toContain("Вань, можешь подсказать?");

  await expect(popup.locator("#alert-focus")).toHaveCount(0);
  await popup.locator("#focus").click();
  await expect.poll(async () => (await state(page)).monitorVolume).toBe(1);
  await popup.locator("#alert-extend").click();
  await expect(popup.locator("#alert-action-status")).toHaveText("Продление отправлено");
  await expect.poll(async () => (await entries(page)).some((entry) => entry.data.includes('"episode.extend"'))).toBe(true);

  await page.evaluate(() => (window as any).FonDebug.serverEmit("alert.update", {
    episode_id: "episode_000001", title: "Вас упомянули: Вань",
    body: "Новый текст эпизода", state: "listening", revision: 2,
    can_extend: true, remaining_ms: 10000,
  }));
  await expect(popup.locator("#alert-body")).toHaveText("Новый текст эпизода");
  await expect(popup.locator("#alert-state")).toContainText("10 с");
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.components.get("background").__fonWebNotifications[0].options.body)).toContain("Новый текст эпизода");
  await page.evaluate(() => (window as any).FonDebug.serverEmit("alert.final", {
    episode_id: "episode_000001", title: "Старая версия",
    body: "Не должна отображаться", state: "ready", revision: 1,
  }));
  await expect(popup.locator("#alert-body")).toHaveText("Новый текст эпизода");
  await page.evaluate(() => (window as any).FonDebug.serverEmit("alert.final", {
    episode_id: "episode_000001", title: "Вас упомянули: Вань",
    body: "Новый текст эпизода", state: "ready", revision: 3,
    can_extend: false, remaining_ms: 0,
  }));
  await expect(popup.locator("#alert-extend")).toBeHidden();
  notification = await page.evaluate(() => (window as any).FonDebug.components.get("background").__fonWebNotifications[0]);
  expect(notification.options.buttons).toBeUndefined();

  // Закрытие системного уведомления скрывает текущую карточку даже при обрыве связи.
  await page.evaluate(() => [...(window as any).FonDebug.sockets].at(-1)?.close());
  await page.evaluate((id) => (window as any).FonDebug.components.get("background").__fonEmitChromeEvent("notifications.onClosed", [id, true]), notificationId);
  await expect(popup.locator("#alert")).toBeHidden();
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.components.get("background").__fonWebNotifications.length)).toBe(0);
  expect((await entries(page)).some((entry) => entry.data.includes('"episode.dismiss"'))).toBe(true);
});

test("при недоступном Web API уведомление возвращается на Chromium API", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  await page.evaluate(() => {
    (window as any).FonDebug.components.get("background").__fonWebNotificationsDisabled = true;
    (window as any).FonDebug.serverEmit("alert.preview", {
      episode_id: "episode_fallback", title: "Вас упомянули",
      body: "Проверка fallback", state: "listening", revision: 1,
    });
  });
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.components.get("background").__fonNotifications.length)).toBe(1);
  expect(await page.evaluate(() => (window as any).FonDebug.components.get("background").__fonWebNotifications.length)).toBe(0);
});

test("LLM-выжимка разделяет контекст, вопрос и уточнения", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  await page.evaluate(() => (window as any).FonDebug.serverEmit("alert.preview", {
    episode_id: "episode_llm", title: "Вас упомянули: Вань",
    body: "Дословный fallback", state: "listening", revision: 1,
    summary_available: false, sound: true, can_extend: true,
  }));
  await expect(popup.locator("#alert-body")).toHaveText("Дословный fallback");

  await page.evaluate(() => (window as any).FonDebug.serverEmit("alert.update", {
    episode_id: "episode_llm", kind: "direct_question",
    title: "Вопрос про фоновый режим iOS",
    body: "Можно ли на iOS заменить polling на push?",
    meeting_context: "Обсуждают доставку статусов клиентам.",
    recent_context: "Сейчас iOS-клиент опрашивает API.",
    question: "Можно ли на iOS заменить polling на push?",
    suggested_clarifications: ["Речь про активное приложение или фон?"],
    state: "listening", llm_state: "ready", revision: 2,
    summary_available: true, sound: true, can_extend: true, remaining_ms: 9000,
  }));
  await expect(popup.locator("#alert-title")).toHaveText("Вопрос про фоновый режим iOS");
  await expect(popup.locator("#alert-body")).toContainText("Что спросили:");
  await expect(popup.locator("#alert-body")).toContainText("Можно ли на iOS заменить polling на push?");
  await expect(popup.locator("#alert-context")).toContainText("О чём встреча:");
  await expect(popup.locator("#alert-context")).toContainText("Что обсуждали:");
  await expect(popup.locator("#alert-clarifications")).toContainText("Речь про активное приложение или фон?");
  await expect(popup.locator("#alert-meta")).toBeHidden();
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.components.get("background").__fonWebNotifications[0].options.body)).toContain("Сейчас обсуждали: Сейчас iOS-клиент опрашивает API.");
  const notification = await page.evaluate(() => (window as any).FonDebug.components.get("background").__fonWebNotifications[0]);
  expect(notification.options.body).toContain("Вопрос: Можно ли на iOS заменить polling на push?");
  expect(notification.options.body).toContain("Контекст встречи: Обсуждают доставку статусов клиентам.");
});

test("клик системного уведомления возвращает в созвон и включает звук", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  await page.evaluate(() => (window as any).FonDebug.serverEmit("alert.preview", {
    episode_id: "episode_actions", title: "Вас упомянули: Вань",
    body: "Вань, есть минута?", state: "listening", revision: 1,
    sound: true, can_extend: true,
  }));
  const notificationId = "fon:episode:episode_actions";
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.components.get("background").__fonWebNotifications.length)).toBe(1);
  await page.evaluate((id) => (window as any).FonDebug.components.get("background").__fonEmitChromeEvent("notificationclick", id), notificationId);
  await expect.poll(async () => (await state(page)).monitorVolume).toBe(1);
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.components.get("background").__fonWebNotifications.length)).toBe(0);
});

test("недоступный health-check показывает ошибку и не запускает PCM", async ({ page }) => {
  await openHarness(page);
  await page.locator("#scenario").selectOption("health-offline");
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Ошибка");
  await expect(popup.locator("#error")).toContainText("health-check");
  expect(await page.evaluate(() => (window as any).FonDebug.getPcmStats().count)).toBe(0);
  expect((await entries(page)).some((entry) => entry.action.includes("offscreen.start") && entry.source === "background")).toBe(false);
});

test("отказ WebSocket возвращает ошибку в popup вместо ложного прослушивания", async ({ page }) => {
  await openHarness(page);
  await page.locator("#scenario").selectOption("ws-offline");
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Ошибка");
  await expect(popup.locator("#error")).not.toBeEmpty();
  expect((await state(page)).phase).toBe("error");
  expect(await page.evaluate(() => (window as any).FonDebug.getPcmStats().count)).toBe(0);
});

test("закрытие вкладки останавливает offscreen и показывает причину", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.getPcmStats().count)).toBeGreaterThan(0);
  await page.locator("#tab-removed").click();
  await expect(popup.locator("#phase")).toHaveText("Ошибка");
  await expect(popup.locator("#error")).toHaveText("Вкладка созвона была закрыта");
  await expect.poll(async () => (await entries(page)).some((entry) => entry.data.includes('"tab_closed"'))).toBe(true);
});

test("смена адреса вкладки останавливает захват с понятной причиной", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  await page.locator("#tab-navigated").click();
  await expect(popup.locator("#phase")).toHaveText("Ошибка");
  await expect(popup.locator("#error")).toHaveText("Вкладка созвона перешла на другой адрес");
  await expect.poll(async () => (await entries(page)).some((entry) => entry.data.includes('"tab_navigated"'))).toBe(true);
});

test("потеря WebSocket во время созвона очищает аудио и показывает ошибку", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect.poll(() => page.evaluate(() => (window as any).FonDebug.getPcmStats().count)).toBeGreaterThan(0);
  await page.evaluate(() => [...(window as any).FonDebug.sockets].at(-1)?.close(1006, "service_lost"));
  await expect(popup.locator("#phase")).toHaveText("Ошибка");
  await expect(popup.locator("#error")).toHaveText("Соединение с локальным сервисом потеряно");
  await expect.poll(async () => (await entries(page)).some((entry) => entry.action.includes("offscreen.failed"))).toBe(true);
});
