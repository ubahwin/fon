import { SERVER_URL } from "../shared/config.js";
import { createEnvelope, createStartMessage } from "../shared/protocol.js";
import type { Envelope, UserSettings } from "../shared/types.js";

let socket: WebSocket | null = null;
let stream: MediaStream | null = null;
let audioContext: AudioContext | null = null;
let sourceNode: MediaStreamAudioSourceNode | null = null;
let workletNode: AudioWorkletNode | null = null;
let monitorGain: GainNode | null = null;
let accepted = false;
let stopping = false;
let activeSessionId: string | null = null;
let acceptedResolve: (() => void) | null = null;
let acceptedReject: ((error: Error) => void) | null = null;

function setStatus(text: string): void {
  const element = document.querySelector("#status");
  if (element) element.textContent = text;
}

function forward(event: Envelope): void {
  void chrome.runtime.sendMessage({ type: "offscreen.event", event }).catch(() => undefined);
}

// Узнаваемый «колокольчик» из трёх восходящих нот, ~1,1 с. Звучит независимо
// от громкости мониторинга созвона и не зависит от системного звука уведомлений.
const ATTENTION_NOTES = [
  { at: 0, frequency: 784, length: 0.32, level: 0.75 },     // G5
  { at: 0.16, frequency: 1047, length: 0.32, level: 0.8 },  // C6
  { at: 0.32, frequency: 1568, length: 0.8, level: 1 },     // G6, длинная
];
const BELL_PARTIALS = [
  { ratio: 1, level: 1, type: "triangle" as OscillatorType },
  { ratio: 2, level: 0.35, type: "sine" as OscillatorType },
  { ratio: 3.01, level: 0.12, type: "sine" as OscillatorType },
];

function playAttentionTone(): void {
  void (async () => {
    const context = new AudioContext();
    const master = context.createGain();
    master.gain.value = 0.9;
    // Компрессор держит громкий сигнал без клиппинга при наложении нот.
    const limiter = context.createDynamicsCompressor();
    limiter.threshold.value = -6;
    limiter.knee.value = 6;
    limiter.ratio.value = 12;
    limiter.attack.value = 0.002;
    limiter.release.value = 0.1;
    master.connect(limiter).connect(context.destination);

    const start = context.currentTime + 0.03;
    let end = start;
    for (const note of ATTENTION_NOTES) {
      const noteStart = start + note.at;
      const noteEnd = noteStart + note.length;
      end = Math.max(end, noteEnd);
      for (const partial of BELL_PARTIALS) {
        const oscillator = context.createOscillator();
        const gain = context.createGain();
        oscillator.type = partial.type;
        oscillator.frequency.setValueAtTime(note.frequency * partial.ratio, noteStart);
        const peak = 0.5 * note.level * partial.level;
        gain.gain.setValueAtTime(0.0001, noteStart);
        gain.gain.exponentialRampToValueAtTime(peak, noteStart + 0.008);
        gain.gain.exponentialRampToValueAtTime(0.0001, noteEnd);
        oscillator.connect(gain).connect(master);
        oscillator.start(noteStart);
        oscillator.stop(noteEnd + 0.02);
      }
    }
    await context.resume();
    setTimeout(() => void context.close(), Math.ceil((end - context.currentTime + 0.2) * 1000));
  })().catch(() => undefined);
}

function handleServerEvent(event: Envelope): void {
  forward(event);
  if (event.type === "session.accepted") {
    acceptedResolve?.();
  } else if (event.type === "session.error") {
    const message = String(event.payload.message ?? "Ошибка локального сервиса");
    acceptedReject?.(new Error(message));
  } else if (event.type === "alert.preview" && event.payload.sound !== false) {
    playAttentionTone();
  }
}

function openSocket(): Promise<WebSocket> {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(SERVER_URL);
    ws.binaryType = "arraybuffer";
    const timeout = setTimeout(() => {
      ws.close();
      reject(new Error("Локальный сервис не ответил на подключение"));
    }, 3000);

    ws.addEventListener("open", () => {
      clearTimeout(timeout);
      resolve(ws);
    }, { once: true });
    ws.addEventListener("error", () => {
      clearTimeout(timeout);
      reject(new Error("Не удалось подключиться к локальному сервису"));
    }, { once: true });
  });
}

async function waitForAcceptance(): Promise<void> {
  const acceptance = new Promise<void>((resolve, reject) => {
    acceptedResolve = resolve;
    acceptedReject = reject;
  });
  const timeout = new Promise<never>((_, reject) => {
    setTimeout(() => reject(new Error("Сервис не подтвердил начало сессии")), 6000);
  });
  await Promise.race([acceptance, timeout]);
}

async function startCapture(payload: Record<string, unknown>): Promise<void> {
  if (activeSessionId) throw new Error("Аудиозахват уже запущен");
  stopping = false;
  accepted = false;

  const sessionId = String(payload.sessionId);
  const streamId = String(payload.streamId);
  const tab = payload.tab as { title: string; url?: string };
  const initialVolume = Number(payload.volume ?? 0);
  const settings = payload.settings as UserSettings | undefined;
  activeSessionId = sessionId;
  setStatus("Подключение к локальному сервису");

  try {
    socket = await openSocket();
    socket.addEventListener("message", (message) => {
      if (typeof message.data !== "string") return;
      try {
        handleServerEvent(JSON.parse(message.data) as Envelope);
      } catch {
        acceptedReject?.(new Error("Сервис вернул некорректное сообщение"));
      }
    });
    socket.addEventListener("close", () => {
      const wasActive = activeSessionId !== null;
      acceptedReject?.(new Error("Локальный сервис разорвал соединение"));
      void cleanupAudio();
      socket = null;
      activeSessionId = null;
      if (wasActive && !stopping) {
        void chrome.runtime.sendMessage({
          type: "offscreen.failed",
          message: "Соединение с локальным сервисом потеряно",
        }).catch(() => undefined);
      }
    });

    setStatus("Получение аудио вкладки");
    stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        mandatory: {
          chromeMediaSource: "tab",
          chromeMediaSourceId: streamId,
        },
      },
      video: false,
    } as MediaStreamConstraints);

    stream.getAudioTracks().forEach((track) => {
      track.addEventListener("ended", () => {
        void chrome.runtime.sendMessage({
          type: "offscreen.failed",
          message: "Chrome остановил аудиопоток вкладки",
        }).catch(() => undefined);
        void stopCapture("track_ended");
      });
    });

    audioContext = new AudioContext();
    await audioContext.audioWorklet.addModule("../audio/pcm-worklet.js");
    sourceNode = audioContext.createMediaStreamSource(stream);
    workletNode = new AudioWorkletNode(audioContext, "fon-pcm-processor", {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      outputChannelCount: [2],
      channelCount: 2,
      channelCountMode: "max",
      processorOptions: { chunkMs: 250 },
    });
    monitorGain = audioContext.createGain();
    monitorGain.gain.value = Math.min(1, Math.max(0, initialVolume));
    sourceNode.connect(workletNode);
    workletNode.connect(monitorGain);
    monitorGain.connect(audioContext.destination);

    workletNode.port.onmessage = (event: MessageEvent) => {
      if (!accepted || !socket || socket.readyState !== WebSocket.OPEN) return;
      if (socket.bufferedAmount > 4 * 1024 * 1024) {
        void chrome.runtime.sendMessage({
          type: "offscreen.failed",
          message: "Локальный сервис не успевает принимать аудио",
        }).catch(() => undefined);
        void stopCapture("backpressure");
        return;
      }
      if (event.data?.type === "pcm") socket.send(event.data.buffer as ArrayBuffer);
    };

    await audioContext.resume();
    socket.send(JSON.stringify(createStartMessage(
      sessionId,
      audioContext.sampleRate,
      tab,
      settings,
    )));
    setStatus("Ожидание подтверждения сессии");
    await waitForAcceptance();
    accepted = true;
    setStatus("Слушаю вкладку");
  } catch (error) {
    await stopCapture("start_failed");
    throw error;
  }
}

async function cleanupAudio(): Promise<void> {
  workletNode?.port.close();
  sourceNode?.disconnect();
  workletNode?.disconnect();
  monitorGain?.disconnect();
  stream?.getTracks().forEach((track) => track.stop());
  if (audioContext && audioContext.state !== "closed") await audioContext.close();
  sourceNode = null;
  workletNode = null;
  monitorGain = null;
  stream = null;
  audioContext = null;
  accepted = false;
}

async function stopCapture(reason = "user_stop"): Promise<void> {
  if (stopping) return;
  stopping = true;
  const sessionId = activeSessionId;
  try {
    if (socket?.readyState === WebSocket.OPEN && sessionId && accepted) {
      socket.send(JSON.stringify(createEnvelope("session.stop", sessionId, { reason })));
      await new Promise((resolve) => setTimeout(resolve, 120));
    }
  } catch {
    // Local cleanup continues even if the service has already disconnected.
  }
  await cleanupAudio();
  const currentSocket = socket;
  socket = null;
  currentSocket?.close(1000, reason);
  activeSessionId = null;
  acceptedResolve = null;
  acceptedReject = null;
  setStatus("Ожидание запуска");
  stopping = false;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  const respond = (operation: () => Promise<unknown>) => {
    void operation().then(sendResponse).catch((error: unknown) => {
      sendResponse({ ok: false, error: error instanceof Error ? error.message : String(error) });
    });
  };

  if (message.type === "offscreen.start") {
    respond(async () => {
      await startCapture(message.payload);
      return { ok: true };
    });
    return true;
  }
  if (message.type === "offscreen.stop") {
    respond(async () => {
      await stopCapture(message.reason);
      return { ok: true };
    });
    return true;
  }
  if (message.type === "offscreen.volume") {
    if (monitorGain && audioContext) {
      monitorGain.gain.setTargetAtTime(message.volume, audioContext.currentTime, 0.015);
    }
    sendResponse({ ok: true });
    return false;
  }
  if (message.type === "offscreen.command") {
    respond(async () => {
      if (!socket || socket.readyState !== WebSocket.OPEN || !activeSessionId) {
        throw new Error("Локальный сервис не подключён");
      }
      socket.send(JSON.stringify(createEnvelope(
        String(message.command),
        activeSessionId,
        {
          episode_id: String(message.episodeId),
          ...(message.command === "topic.mute" ? { duration_sec: 1800 } : {}),
        },
      )));
      return { ok: true };
    });
    return true;
  }
  if (message.type === "offscreen.status") {
    sendResponse({ ok: true, active: activeSessionId !== null, accepted });
    return false;
  }
  return false;
});
