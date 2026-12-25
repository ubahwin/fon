import { copyFileSync, cpSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const extensionRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const projectRoot = resolve(extensionRoot, "../..");
const dist = resolve(extensionRoot, "dist");

function copy(source, destination) {
  const target = resolve(dist, destination);
  mkdirSync(dirname(target), { recursive: true });
  copyFileSync(resolve(extensionRoot, source), target);
}

copy("manifest.json", "manifest.json");
copy("src/popup/index.html", "popup/index.html");
copy("src/popup/index.css", "popup/index.css");
copy("src/details/index.html", "details/index.html");
copy("src/details/index.css", "details/index.css");
copy("src/offscreen/index.html", "offscreen/index.html");
copy("src/audio/pcm-worklet.js", "audio/pcm-worklet.js");
cpSync(resolve(extensionRoot, "assets"), resolve(dist, "assets"), { recursive: true });

function readToken() {
  if (process.env.FON_AUTH_TOKEN) return process.env.FON_AUTH_TOKEN;
  const envPath = resolve(projectRoot, ".env");
  if (!existsSync(envPath)) {
    throw new Error("Не найден .env. Выполните npm run setup в корне проекта.");
  }
  const line = readFileSync(envPath, "utf8")
    .split(/\r?\n/)
    .find((entry) => entry.startsWith("FON_AUTH_TOKEN="));
  const token = line?.slice("FON_AUTH_TOKEN=".length).trim();
  if (!token) throw new Error("В .env отсутствует FON_AUTH_TOKEN");
  return token;
}

const configPath = resolve(dist, "shared/config.js");
const config = readFileSync(configPath, "utf8");
if (!config.includes('"__FON_AUTH_TOKEN__"')) {
  throw new Error("Не найден placeholder токена в собранном config.js");
}
writeFileSync(configPath, config.replace('"__FON_AUTH_TOKEN__"', JSON.stringify(readToken())));

for (const required of [
  "background/index.js",
  "offscreen/index.js",
  "popup/index.js",
  "details/index.js",
  "audio/pcm-worklet.js",
  "assets/icon-128.png",
]) {
  if (!existsSync(resolve(dist, required))) throw new Error(`Сборка не содержит ${required}`);
}

console.log("Расширение собрано: apps/extension/dist");
