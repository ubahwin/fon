import { defineConfig } from "@playwright/test";
import { existsSync } from "node:fs";

const installedChrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

export default defineConfig({
  testDir: "./browser-tests",
  timeout: 20_000,
  expect: { timeout: 5_000 },
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:4173",
    browserName: "chromium",
    headless: true,
    viewport: { width: 1280, height: 900 },
    launchOptions: {
      ...(existsSync(installedChrome) ? { executablePath: installedChrome } : {}),
      args: ["--autoplay-policy=no-user-gesture-required"],
    },
    trace: "retain-on-failure",
  },
  webServer: {
    command: "node scripts/debug-server.mjs --port 4173",
    url: "http://127.0.0.1:4173/extension/manifest.json",
    reuseExistingServer: false,
    timeout: 10_000,
  },
});
