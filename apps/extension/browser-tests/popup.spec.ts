import { expect, test } from "@playwright/test";

const idleState = {
  phase: "idle",
  monitorVolume: 0,
  asrReady: false,
  llmReady: false,
};

test.beforeEach(async ({ page }) => {
  await page.addInitScript((initialState) => {
    const messages: Array<Record<string, unknown>> = [];
    const listeners: Array<(message: Record<string, unknown>) => void> = [];
    let state: Record<string, unknown> = { ...initialState };
    Object.assign(window, {
      __popupMessages: messages,
      __popupState: () => state,
      __popupEmit: (message: Record<string, unknown>) => listeners.forEach((listener) => listener(message)),
    });

    const chromeMock = {
      tabs: {
        query: async () => [{ id: 42, title: "Тестовый созвон", url: "https://meet.example/call" }],
      },
      runtime: {
        onMessage: { addListener: (listener: (message: Record<string, unknown>) => void) => listeners.push(listener) },
        sendMessage: async (message: Record<string, unknown>) => {
          messages.push(message);
          if (message.type === "session.start") {
            state = { ...state, phase: "listening", sessionId: "session-1", tabId: 42, tabTitle: "Тестовый созвон" };
          } else if (message.type === "session.stop") {
            state = { ...state, phase: "idle", sessionId: undefined, tabId: undefined };
          } else if (message.type === "monitor.set") {
            state = { ...state, monitorVolume: message.volume };
          }
          return { ok: true, state };
        },
      },
    };
    Object.assign(window, { chrome: chromeMock });
  }, idleState);
});

test("собранный popup загружается и кнопка запускает слушивание активной вкладки", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/extension/popup/index.html");

  await expect.poll(() => page.evaluate(() => (window as any).__popupMessages.map((message: any) => message.type))).toContain("session.getState");
  await page.getByRole("button", { name: "Слушать эту вкладку" }).click();

  await expect.poll(() => page.evaluate(() => (window as any).__popupMessages)).toContainEqual({ type: "session.start", tabId: 42 });
  await expect(page.locator("#phase")).toHaveText("Слушает");
  await expect(page.locator("#tab-title")).toHaveText("Тестовый созвон");
  await expect(page.locator("#stop")).toBeVisible();
  expect(errors).toEqual([]);
});

test("popup отправляет stop и громкость, показывает ошибку ответа", async ({ page }) => {
  await page.addInitScript(() => {
    const original = (window as any).chrome.runtime.sendMessage;
    (window as any).chrome.runtime.sendMessage = async (message: Record<string, unknown>) => {
      if (message.type === "session.stop") return { ok: false, error: "Тестовая ошибка остановки" };
      return original(message);
    };
    (window as any).__popupState().phase = "listening";
    (window as any).__popupState().sessionId = "session-1";
    (window as any).__popupState().tabId = 42;
  });
  await page.goto("/extension/popup/index.html");
  await expect(page.locator("#stop")).toBeVisible();

  await page.locator("#volume").fill("37");
  await expect.poll(() => page.evaluate(() => (window as any).__popupMessages)).toContainEqual({ type: "monitor.set", volume: 0.37 });
  await expect(page.locator("#volume-value")).toHaveText("37%");

  await page.locator("#stop").click();
  await expect(page.locator("#error")).toHaveText("Тестовая ошибка остановки");
  await expect(page.locator("#error")).toBeVisible();
});
