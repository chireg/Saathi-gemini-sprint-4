/**
 * AudioWorkletProcessor that captures mono float32 microphone samples,
 * downsamples to 16 kHz, converts to 16-bit signed LE PCM, and posts
 * chunks (~100 ms / 1600 samples) to the main thread.
 */
class SaathiPcmCaptureProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const processorOptions = (options && options.processorOptions) || {};
    this.targetSampleRate = processorOptions.targetSampleRate || 16000;
    this.chunkSamples = processorOptions.chunkSamples || 1600;
    this.resampleRemainder = [];
    this.pcmBuffer = new Int16Array(this.chunkSamples);
    this.pcmOffset = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0) {
      return true;
    }
    const channelData = input[0];
    if (!channelData || channelData.length === 0) {
      return true;
    }

    const ratio = sampleRate / this.targetSampleRate;
    const combined =
      this.resampleRemainder.length > 0
        ? new Float32Array(this.resampleRemainder.length + channelData.length)
        : channelData;

    if (this.resampleRemainder.length > 0) {
      combined.set(this.resampleRemainder, 0);
      combined.set(channelData, this.resampleRemainder.length);
      this.resampleRemainder = [];
    }

    if (ratio === 1) {
      for (let i = 0; i < combined.length; i++) {
        this._pushSample(combined[i]);
      }
      return true;
    }

    let pos = 0;
    while (pos + ratio <= combined.length) {
      const start = Math.floor(pos);
      const end = Math.min(combined.length, Math.floor(pos + ratio));
      let sum = 0;
      let count = 0;
      for (let i = start; i < end; i++) {
        sum += combined[i];
        count++;
      }
      this._pushSample(count > 0 ? sum / count : combined[start]);
      pos += ratio;
    }

    const leftoverStart = Math.floor(pos);
    if (leftoverStart < combined.length) {
      this.resampleRemainder = Array.from(combined.subarray(leftoverStart));
    }

    return true;
  }

  _pushSample(sample) {
    const clamped = Math.max(-1, Math.min(1, sample));
    const s16 = clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767);
    this.pcmBuffer[this.pcmOffset++] = s16;
    if (this.pcmOffset >= this.chunkSamples) {
      const out = this.pcmBuffer.slice(0);
      this.port.postMessage(out.buffer, [out.buffer]);
      this.pcmOffset = 0;
    }
  }
}

registerProcessor("saathi-pcm-capture", SaathiPcmCaptureProcessor);
