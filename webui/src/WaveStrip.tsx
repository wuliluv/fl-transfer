import { useCallback, useEffect, useState } from "react";
import type { Bridge } from "./api";
import { withLimit } from "./api";
import { useCanvas } from "./useCanvas";

// For compressed formats use the WebView's decoder at a low preview rate.
// Large files can still stream on click without buffering a complete decode here.
async function decodedPeaks(url: string, signal: AbortSignal) {
  if (!url.startsWith("/__audio/")) return [];
  const response = await fetch(url, { signal });
  const bytes = Number(response.headers.get("Content-Length"));
  if (!response.ok || !bytes || bytes > 64 * 1024 * 1024) {
    await response.body?.cancel();
    return [];
  }
  const data = await response.arrayBuffer();
  if (signal.aborted) return [];
  const context = new OfflineAudioContext(1, 1, 8000);
  const buffer = await context.decodeAudioData(data);
  const count = Math.min(320, buffer.length);
  const result = new Array<number>(2 * count).fill(0);
  for (let ch = 0; ch < buffer.numberOfChannels; ch++) {
    const samples = buffer.getChannelData(ch);
    for (let i = 0; i < count; i++) {
      const end = Math.floor((i + 1) * samples.length / count);
      let low = result[2 * i], high = result[2 * i + 1];
      for (let j = Math.floor(i * samples.length / count); j < end; j++) {
        low = Math.min(low, samples[j]);
        high = Math.max(high, samples[j]);
      }
      result[2 * i] = low;
      result[2 * i + 1] = high;
    }
  }
  return result;
}

/** Peak columns from the Python side, drawn as a filled waveform. */
export default function WaveStrip({ api, sample, ink }: { api: Bridge; sample: string; ink: string }) {
  const [columns, setColumns] = useState<number[] | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setColumns(null);
    withLimit(async () => {
      if (signal.aborted) return [];
      const wave = await api.wave(sample);
      if (signal.aborted) return [];
      return wave?.columns ?? decodedPeaks(sample, signal);
    }).catch(() => []).then(peaks => {
      if (!signal.aborted) setColumns(peaks);
    });
    return () => controller.abort();
  }, [api, sample]);

  const ref = useCanvas(useCallback((ctx, w, h) => {
    if (!columns) return;
    if (!columns.length) {
      ctx.strokeStyle = "rgba(255,255,255,0.35)";
      ctx.beginPath();
      ctx.moveTo(0, h / 2);
      ctx.lineTo(w, h / 2);
      ctx.stroke();
      ctx.fillStyle = "rgba(255,255,255,0.35)";
      ctx.font = "11px system-ui, sans-serif";
      ctx.fillText("没有波形预览", 8, h / 2 - 6);
      return;
    }
    const count = columns.length / 2;
    ctx.fillStyle = ink;
    for (let i = 0; i < count; i++) {
      const x = (i / count) * w;
      const low = (1 - columns[i * 2]) / 2;
      const high = (1 - columns[i * 2 + 1]) / 2;
      const y0 = Math.min(low, high) * h;
      const y1 = Math.max(low, high) * h + 1;
      ctx.fillRect(x, y0, Math.max(1, w / count - 0.4), Math.max(1, y1 - y0));
    }
  }, [columns, ink]));

  return <canvas ref={ref} className="wave-strip" />;
}
