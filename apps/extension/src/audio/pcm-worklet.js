class FonPcmProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const chunkMs = options.processorOptions?.chunkMs ?? 250;
    this.chunkFrames = Math.max(128, Math.round(sampleRate * chunkMs / 1000));
    this.pending = new Int16Array(this.chunkFrames);
    this.offset = 0;
  }

  process(inputs, outputs) {
    const input = inputs[0];
    const output = outputs[0];
    if (!input || input.length === 0 || !input[0]) return true;

    const frameCount = input[0].length;
    for (let channel = 0; channel < output.length; channel += 1) {
      const source = input[Math.min(channel, input.length - 1)];
      if (source && output[channel]) output[channel].set(source);
    }

    for (let frame = 0; frame < frameCount; frame += 1) {
      let mixed = 0;
      for (let channel = 0; channel < input.length; channel += 1) {
        mixed += input[channel]?.[frame] ?? 0;
      }
      mixed /= input.length;
      const clipped = Math.max(-1, Math.min(1, mixed));
      this.pending[this.offset] = clipped < 0 ? clipped * 32768 : clipped * 32767;
      this.offset += 1;

      if (this.offset === this.chunkFrames) {
        const buffer = this.pending.buffer;
        this.port.postMessage({ type: "pcm", buffer, sampleRate }, [buffer]);
        this.pending = new Int16Array(this.chunkFrames);
        this.offset = 0;
      }
    }
    return true;
  }
}

registerProcessor("fon-pcm-processor", FonPcmProcessor);
