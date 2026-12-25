import { expect, test, type Page } from "@playwright/test";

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

test("настройки сохраняются и попадают в следующий session.start", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#settings").click();
  await expect.poll(async () => (await entries(page)).some((entry) => entry.action.includes("chrome.tabs.create") && entry.data.includes("details/index.html#settings"))).toBe(true);
  const details = page.frameLocator("#details-frame");
  await details.locator("#user-name").fill("Иван Тест");
  await details.locator("#strong-triggers").fill("Ваня\nИванушка");
  await details.locator("#domain-triggers").fill("iOS\nAndroid");
  await details.locator("#asr-corrections").fill("поллинг => polling\nай о с => iOS");
  await details.locator("#default-volume").fill("42");
  await details.locator("#strong-cooldown").fill("15");
  await details.locator("#domain-cooldown").fill("90");
  await details.locator("#episode-default").fill("14");
  await details.locator("#episode-hard-cap").fill("25");
  await details.locator("#save-transcript").uncheck();
  await details.getByRole("button", { name: "Сохранить настройки" }).click();
  await expect(details.locator("#settings-status")).toContainText("Сохранено");
  expect((await state(page)).settings.userName).toBe("Иван Тест");
  expect((await state(page)).monitorVolume).toBe(0.42);

  await expect(popup.locator("#retention")).toHaveText("Не сохраняется");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  const startEntry = (await entries(page)).find((entry) => entry.action.includes("session.start") && entry.source === "offscreen");
  const message = JSON.parse(startEntry.data);
  expect(message.payload.triggers).toMatchObject({
    user_name: "Иван Тест",
    strong: ["Ваня", "Иванушка"],
    domain: ["iOS", "Android"],
    asr_corrections: [{ wrong: "поллинг", correct: "polling" }, { wrong: "ай о с", correct: "iOS" }],
    strong_cooldown_sec: 15,
    domain_cooldown_sec: 90,
    episode_default_sec: 14,
    episode_hard_cap_sec: 25,
  });
  expect(message.payload.retention.save_transcript).toBe(false);
  expect(message.payload.auth_token).toBe("••••");
  expect(pageErrors).toEqual([]);
});

test("большая история показывает доменную карточку, mute и скачивание Markdown", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  await page.locator("#server-domain").click();
  const details = page.frameLocator("#details-frame");
  await expect(details.locator("#current-alert")).toHaveCount(0);
  await expect(details.locator("#history-list .history-item")).toHaveCount(1);
  await expect(details.locator("#history-list .history-item h3")).toHaveText("Новая тема: фоновый режим iOS");
  await expect(details.locator("#history-list")).toContainText("ios-background");
  await details.locator(".history-mute").click();
  await expect(details.locator("#history-action-status")).toContainText("Тема отключена на 30 минут");
  await expect.poll(async () => (await entries(page)).some((entry) => entry.data.includes('"topic.mute"') && entry.data.includes('"duration_sec": 1800'))).toBe(true);

  const downloadPromise = page.waitForEvent("download");
  await details.locator("#export").click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^fon-.+\.md$/);
  await expect(details.locator("#export-status")).toHaveText("Markdown скачан");

  await page.evaluate(() => (window as any).FonDebug.serverEmit("episode.closed", { episode_id: "episode_domain_1" }));
  await expect(details.locator(".history-mute")).toHaveCount(0);
  await expect(details.locator("#history-list .history-item")).toHaveCount(1);
  await expect(details.locator("#history-list")).toContainText("ios-background");
});

test("история эпизодов ограничена 30 записями и прокручивается отдельно", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  const details = page.frameLocator("#details-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  await page.evaluate(() => {
    for (let index = 0; index < 35; index += 1) {
      (window as any).FonDebug.serverEmit("alert.final", {
        episode_id: `history_${index}`, title: `Эпизод ${index}`,
        body: "Контекст эпизода для проверки прокрутки", state: "ready", revision: 1,
        can_extend: false,
      });
    }
  });
  await expect(details.locator("#history-list .history-item")).toHaveCount(30);
  const scroll = await page.locator("#details-frame").evaluate((frame) => {
    const element = (frame as HTMLIFrameElement).contentDocument!.querySelector("#history-list")!;
    return {
      overflowY: getComputedStyle(element).overflowY,
      scrollHeight: element.scrollHeight,
      clientHeight: element.clientHeight,
    };
  });
  expect(scroll.overflowY).toBe("auto");
  expect(scroll.scrollHeight).toBeGreaterThan(scroll.clientHeight);
  await expect(details.locator("#history-list .history-item").first()).toContainText("Эпизод 34");
});

test("настройки изолированно проверяют системное уведомление Chrome", async ({ page }) => {
  await openHarness(page);
  const details = page.frameLocator("#details-frame");
  await details.locator("#notification-test").click();
  await expect(details.locator("#notification-test-status")).toContainText("Chromium API принял уведомление");
  const notification = await page.evaluate(() => (window as any).FonDebug.components.get("background").__fonNotifications.at(-1));
  expect(notification.id).toBe("fon:notification-test");
  expect(notification.options.requireInteraction).toBeUndefined();
  expect(notification.options.buttons).toBeUndefined();
});

test("настройки изолированно проверяют Web Notifications для Dia", async ({ page }) => {
  await openHarness(page);
  const details = page.frameLocator("#details-frame");
  await details.locator("#notification-web-test").click();
  await expect(details.locator("#notification-test-status")).toContainText("Web Notifications API принял уведомление");
  const notification = await page.evaluate(() => (window as any).FonDebug.components.get("background").__fonWebNotifications.at(-1));
  expect(notification.tag).toBe("fon:notification-web-test");
  expect(notification.options.requireInteraction).toBeUndefined();
  expect(notification.options.actions).toBeUndefined();
});

test("остановленную сессию можно полностью удалить с подтверждением", async ({ page }) => {
  await openHarness(page);
  const popup = page.frameLocator("#popup-frame");
  const details = page.frameLocator("#details-frame");
  await popup.locator("#start").click();
  await expect(popup.locator("#phase")).toHaveText("Слушает");
  await expect(details.locator("#delete-session")).toBeDisabled();
  await popup.locator("#stop").click();
  await expect(popup.locator("#phase")).toHaveText("Не слушает");
  await expect(details.locator("#delete-session")).toBeEnabled();
  page.once("dialog", (dialog) => void dialog.accept());
  await details.locator("#delete-session").click();
  await expect(details.locator("#export-status")).toHaveText("Данные сессии удалены");
  expect((await state(page)).lastSessionId).toBeUndefined();
  const deleteEntry = (await entries(page)).find((entry) => entry.data.includes('"DELETE"'));
  expect(deleteEntry).toBeDefined();
  expect(deleteEntry.data).not.toContain("test-local-token");
  expect(deleteEntry.data).toContain("••••");
});
