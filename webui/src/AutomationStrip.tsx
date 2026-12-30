import { useCallback } from "react";
import type { ClipView } from "./types";
import { useCanvas } from "./useCanvas";

export default function AutomationStrip({ clip, ink }: { clip: ClipView; ink: string }) {
  const count = clip.pointCount ?? 0;
  const ref = useCanvas(useCallback((ctx, w, h) => {
    const points = clip.curve;
    if (!points?.length || w < 10 || h < 10) return;
    const x = (t: number) => 4 + t * (w - 8);
    const y = (value: number) => 4 + (1 - value) * (h - 8);
    const trace = new Path2D();
    trace.moveTo(x(points[0][0]), y(points[0][1]));
    for (const [t, value] of points) trace.lineTo(x(t), y(value));
    const area = new Path2D(trace);
    area.lineTo(w - 4, h);
    area.lineTo(4, h);
    area.closePath();
    const shade = ctx.createLinearGradient(0, 0, 0, h);
    shade.addColorStop(0, ink);
    shade.addColorStop(1, "transparent");
    ctx.save();
    ctx.globalAlpha = .27;
    ctx.fillStyle = shade;
    ctx.fill(area);
    ctx.globalAlpha = 1;
    ctx.strokeStyle = ink;
    ctx.lineWidth = 1.85;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.stroke(trace);
    if (count <= Math.max(12, w / 8)) {
      ctx.fillStyle = "#13243b";
      ctx.lineWidth = 1.45;
      for (const [t, value, dot] of points) {
        if (!dot) continue;
        ctx.beginPath();
        ctx.arc(x(t), y(value), 2.55, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      }
    }
    ctx.restore();
  }, [clip.curve, count, ink]));
  return <canvas ref={ref} className="automation-strip" role="img" aria-label={"自动化曲线，" + count + " 个控制点"}/>;
}
