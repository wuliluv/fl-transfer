import { useCallback, useMemo } from "react";
import type { ClipView } from "./types";
import { useCanvas } from "./useCanvas";

/** Notes as FL draws them: one short bar per note, pitch up the card, time to the right. */
export default function NoteStrip({ clip, ink }: { clip: ClipView; ink: string }) {
  const lines = useMemo(() => {
    const notes = clip.notes;
    const out: number[][] = [];
    for (let i = 0; i + 2 < notes.length; i += 3) out.push([notes[i], notes[i + 1], notes[i + 2]]);
    return out;
  }, [clip.notes]);

  const ref = useCanvas(useCallback((ctx, w, h) => {
    if (!lines.length) {
      ctx.fillStyle = "rgba(255,255,255,0.35)";
      ctx.font = "11px system-ui, sans-serif";
      ctx.fillText("没有音符", 8, h / 2 + 4);
      return;
    }
    const span = Math.max(clip.length, 1);
    let low = 131;
    let high = 0;
    for (const [, , key] of lines) {
      low = Math.min(low, key);
      high = Math.max(high, key);
    }
    const room = Math.max(high - low, 9);
    const base = (high + low - room) / 2;
    const rowH = Math.max(2.5, Math.min(6, (h - 8) / room));
    ctx.fillStyle = ink;
    for (const [start, length, key] of lines) {
      const x = (start / span) * (w - 2);
      const y = h - 5 - ((key - base) / room) * (h - 10) - rowH / 2;
      const bw = Math.max(2, (length / span) * (w - 2));
      ctx.fillRect(Math.round(x), Math.round(y), Math.max(3, bw - 1), Math.max(2, rowH - 0.5));
    }
  }, [lines, clip.length, ink]));

  return <canvas ref={ref} className="note-strip" />;
}
