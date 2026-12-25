import { AUTH_TOKEN, PROTOCOL_VERSION } from "./config.js";
import { defaultSettings } from "./state.js";
import type { Envelope, StartPayload, UserSettings } from "./types.js";

export function createEnvelope<T>(
  type: string,
  sessionId: string,
  payload: T,
): Envelope<T> {
  return {
    v: PROTOCOL_VERSION,
    type,
    session_id: sessionId,
    event_id: crypto.randomUUID(),
    ts: new Date().toISOString(),
    payload: payload as T,
  };
}

export function createStartMessage(
  sessionId: string,
  sampleRate: number,
  tab: { title: string; url?: string },
  settings: UserSettings = defaultSettings(),
): Envelope<StartPayload> {
  return createEnvelope<StartPayload>("session.start", sessionId, {
    auth_token: AUTH_TOKEN,
    tab: { ...tab, service_hint: "generic_browser_call" },
    locale: "ru",
    audio: {
      encoding: "pcm_s16le",
      sample_rate: sampleRate,
      channels: 1,
      chunk_ms: 250,
    },
    triggers: {
      user_name: settings.userName,
      strong: [...settings.strongTriggers],
      domain: [...settings.domainTriggers],
      asr_corrections: settings.asrCorrections.map((item) => ({ ...item })),
      strong_cooldown_sec: settings.strongCooldownSec,
      domain_cooldown_sec: settings.domainCooldownSec,
      episode_default_sec: settings.episodeDefaultSec,
      episode_hard_cap_sec: settings.episodeHardCapSec,
    },
    retention: {
      save_transcript: settings.saveTranscript,
      save_audio: false,
    },
  });
}
