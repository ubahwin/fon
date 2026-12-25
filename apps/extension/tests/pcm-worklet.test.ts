import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import vm from "node:vm";
import { describe, expect, it, vi } from "vitest";

function loadProcessor() {
  let Processor: (new (options: unknown) => {
    process: (inputs: Float32Array[][][], outputs: Float32Array[][][]) => boolean;
    port: { postMessage: ReturnType<typeof vi.fn> };
  }) | undefined;
  const postMessage = vi.fn();
  class AudioWorkletProcessorMock {
    port = { postMessage };
  }
  const context = {
    AudioWorkletProcessor: AudioWorkletProcessorMock,
    sampleRate: 48000,
    registerProcessor: (_name: string, constructor: typeof Processor) => {
      Processor = constructor;
    },
  };
  const code = readFileSync(resolve("src/audio/pcm-worklet.js"), "utf8");
  vm.runInNewContext(code, context);
  if (!Processor) throw new Error("Worklet processor was not registered");
  return { Processor, postMessage };
}

describe("PCM AudioWorklet", () => {
  it("mixes stereo to mono PCM16 and emits exactly 250 ms chunks", () => {
    const { Processor, postMessage } = loadProcessor();
    const processor = new Processor({ processorOptions: { chunkMs: 250 } });
    const frames = 12000;
    const left = new Float32Array(frames).fill(0.25);
    const right = new Float32Array(frames).fill(0.25);
    const outputLeft = new Float32Array(frames);
    const outputRight = new Float32Array(frames);

    const keepAlive = processor.process([[left, right]], [[outputLeft, outputRight]]);

    expect(keepAlive).toBe(true);
    expect(postMessage).toHaveBeenCalledTimes(1);
    const message = postMessage.mock.calls[0]?.[0] as { type: string; buffer: ArrayBuffer };
    expect(message.type).toBe("pcm");
    expect(message.buffer.byteLength).toBe(24000);
    const pcm = new Int16Array(message.buffer);
    expect(pcm[0]).toBe(8191);
    expect(pcm[pcm.length - 1]).toBe(8191);
    expect(outputLeft[0]).toBe(0.25);
    expect(outputRight[0]).toBe(0.25);
  });

  it("does not emit a chunk before enough samples are accumulated", () => {
    const { Processor, postMessage } = loadProcessor();
    const processor = new Processor({ processorOptions: { chunkMs: 250 } });
    const input = new Float32Array(128).fill(0.5);
    processor.process([[input]], [[new Float32Array(128)]]);
    expect(postMessage).not.toHaveBeenCalled();
  });
});
