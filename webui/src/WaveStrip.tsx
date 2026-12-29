import { useCallback, useEffect, useState } from "react";
import type { Bridge } from "./api";
import { withLimit } from "./api";
import { useCanvas } from "./useCanvas";

/** Peak columns from the Python side, drawn as a filled waveform. */
export default function WaveStrip({ api, sample, ink }: { api: Bridge; sample: string; ink: string }) {
  const [columns, setColumns] = useState<number[] | null>(null);

  useEffect(() => {
    let alive = true;
    setColumns(null);
    withLimit(() => alive ? api.wave(sample) : Promise.resolve(null)).catch(() => null).then((wave) => {
      if (alive) setColumns(wave ? wave.columns : []);
    });
    return () => {
      alive = false;
    };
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
