export const SERVICE_URL = "http://127.0.0.1:8765";
export const HEALTH_URL = `${SERVICE_URL}/health`;
export const SERVER_URL = "ws://127.0.0.1:8765/v1/session";
export const AUTH_TOKEN = "__FON_AUTH_TOKEN__";
export const PROTOCOL_VERSION = 1 as const;
/** Сколько карточка эпизода живёт в popup с момента обращения. */
export const ALERT_LIFETIME_MS = 90_000;

export function assertConfiguredAuthToken(token: string = AUTH_TOKEN): void {
  if (token === "__FON_AUTH_TOKEN__") {
    throw new Error(
      "Эта копия расширения взята из ZIP и ещё не настроена. Запустите Install Fon.command и загрузите dist из ~/Library/Application Support/Fon/app/apps/extension/dist",
    );
  }
}
