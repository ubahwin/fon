import { createServer } from "node:http";
import { readFileSync, existsSync, statSync } from "node:fs";
import { dirname, extname, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const extensionRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const distRoot = resolve(extensionRoot, "dist");
const harnessRoot = resolve(extensionRoot, "debug");
const args = process.argv.slice(2);
const portIndex = args.indexOf("--port");
const port = Number(portIndex >= 0 ? args[portIndex + 1] : process.env.PORT || 4173);

const mimeTypes = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".png": "image/png",
  ".svg": "image/svg+xml",
};

function send(response, status, body, type = "text/plain; charset=utf-8") {
  response.writeHead(status, {
    "Content-Type": type,
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
  });
  response.end(body);
}

function safePath(root, pathname) {
  const target = resolve(root, `.${pathname}`);
  return target === root || target.startsWith(`${root}${sep}`) ? target : null;
}

function injectHarness(html, component) {
  return html.replace(
    "<head>",
    `<head>\n<script>window.__FON_COMPONENT__=${JSON.stringify(component)};</script>\n<script src="/harness/component.js"></script>`,
  );
}

const server = createServer((request, response) => {
  const url = new URL(request.url || "/", `http://${request.headers.host}`);
  const pathname = decodeURIComponent(url.pathname);

  if (pathname === "/" || pathname === "/index.html") {
    return send(response, 200, readFileSync(resolve(harnessRoot, "index.html")), mimeTypes[".html"]);
  }

  if (pathname === "/extension/background/debug.html") {
    const mock = url.searchParams.has("debug")
      ? `<script>window.__FON_COMPONENT__="background";</script><script src="/harness/component.js"></script>`
      : "";
    return send(response, 200, `<!doctype html><html lang="ru"><head><meta charset="UTF-8">${mock}</head><body>Фон: background debug host<script type="module" src="./index.js"></script></body></html>`, mimeTypes[".html"]);
  }

  if (pathname.startsWith("/harness/")) {
    const target = safePath(harnessRoot, pathname.slice("/harness".length));
    if (!target || !existsSync(target) || !statSync(target).isFile()) return send(response, 404, "Not found");
    return send(response, 200, readFileSync(target), mimeTypes[extname(target)] || "application/octet-stream");
  }

  if (pathname.startsWith("/extension/")) {
    const target = safePath(distRoot, pathname.slice("/extension".length));
    // Deliberately no extension or directory-index resolution: Chrome must resolve
    // exactly the same module URLs when the unpacked extension is loaded.
    if (!target || !existsSync(target) || !statSync(target).isFile()) return send(response, 404, "Not found");
    const type = mimeTypes[extname(target)] || "application/octet-stream";
    let body = readFileSync(target);
    if (url.searchParams.has("debug") && extname(target) === ".html") {
      const component = pathname.includes("/popup/") ? "popup" : pathname.includes("/details/") ? "details" : "offscreen";
      body = Buffer.from(injectHarness(body.toString("utf8"), component));
    }
    return send(response, 200, body, type);
  }

  return send(response, 404, "Not found");
});

server.listen(port, "127.0.0.1", () => {
  console.log(`Стенд Фона: http://127.0.0.1:${port}/`);
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => server.close(() => process.exit(0)));
}
