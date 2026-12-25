export type SessionPhase = "idle" | "starting" | "listening" | "stopping" | "error";

export interface AudioStats {
  chunks: number;
  bytes_received: number;
  input_samples: number;
  audio_duration_ms: number;
  normalized_samples: number;
  last_rms: number;
  ring_buffer_bytes?: number;
  debug_audio_enabled?: boolean;
  asr_queue_size?: number;
  transcript_segments?: number;
}

export interface TranscriptSegment {
  segment_id: string;
  start_ms: number;
  end_ms: number;
  speaker_id?: string | null;
  text: string;
  revision: number;
  is_final?: boolean;
  inference_ms?: number;
}

export interface AlertPayload {
  episode_id?: string;
  kind?: string;
  title: string;
  body?: string;
  question?: string | null;
  meeting_context?: string;
  recent_context?: string;
  state: string;
  llm_state?: "forming" | "ready" | null;
  revision: number;
  trigger?: { kind: string; matched_text: string; audio_time_ms: number; detected_at?: string };
  actions?: string[];
  sound?: boolean;
  can_extend?: boolean;
  remaining_ms?: number;
  summary_available?: boolean;
  suggested_clarifications?: string[];
  fallback_note?: string;
  topic_key?: string;
}

export interface AsrCorrection {
  wrong: string;
  correct: string;
}

export interface UserSettings {
  userName: string;
  strongTriggers: string[];
  domainTriggers: string[];
  asrCorrections: AsrCorrection[];
  monitorVolume: number;
  strongCooldownSec: number;
  domainCooldownSec: number;
  episodeDefaultSec: number;
  episodeHardCapSec: number;
  saveTranscript: boolean;
}

export interface ExtensionState {
  phase: SessionPhase;
  sessionId?: string;
  lastSessionId?: string;
  tabId?: number;
  windowId?: number;
  tabTitle?: string;
  tabUrl?: string;
  monitorVolume: number;
  microphoneEnabled?: boolean;
  microphonePending?: boolean;
  lastError?: string;
  stats?: AudioStats;
  asrReady: boolean;
  asrError?: string;
  llmReady: boolean;
  transcript: TranscriptSegment[];
  lastAlert?: AlertPayload;
  /** Date.now(), после которого карточка lastAlert скрывается сама. */
  alertExpiresAt?: number;
  alertHistory: AlertPayload[];
  settings: UserSettings;
}

export interface Envelope<T = Record<string, unknown>> {
  v: 1;
  type: string;
  session_id: string;
  event_id: string;
  ts: string;
  payload: T;
}

export interface StartPayload {
  auth_token: string;
  tab: {
    title: string;
    url?: string;
    service_hint: string;
  };
  locale: string;
  audio: {
    encoding: "pcm_s16le";
    sample_rate: number;
    channels: 1;
    chunk_ms: 250;
  };
  triggers: {
    user_name: string;
    strong: string[];
    domain: string[];
    asr_corrections: AsrCorrection[];
    strong_cooldown_sec: number;
    domain_cooldown_sec: number;
    episode_default_sec: number;
    episode_hard_cap_sec: number;
  };
  retention: {
    save_transcript: boolean;
    save_audio: false;
  };
}

export type RuntimeMessage =
  | { type: "session.start"; tabId: number }
  | { type: "session.stop" }
  | { type: "session.getState" }
  | { type: "meeting.focus" }
  | { type: "meeting.microphone"; action: "status" | "toggle" }
  | { type: "monitor.set"; volume: number }
  | { type: "episode.extend"; episodeId: string }
  | { type: "episode.dismiss"; episodeId: string }
  | { type: "topic.mute"; episodeId: string }
  | { type: "settings.update"; settings: UserSettings }
  | { type: "details.open"; section?: "details" | "settings" }
  | { type: "notification.test"; channel?: "chromium" | "web" }
  | { type: "session.forget"; sessionId: string }
  | { type: "state.changed"; state: ExtensionState }
  | { type: "offscreen.start"; payload: Record<string, unknown> }
  | { type: "offscreen.stop"; reason?: string }
  | { type: "offscreen.volume"; volume: number }
  | { type: "offscreen.command"; command: string; episodeId: string }
  | { type: "offscreen.status" }
  | { type: "offscreen.event"; event: Envelope<never> }
  | { type: "offscreen.failed"; message: string };
