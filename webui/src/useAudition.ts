import { useCallback, useEffect, useRef, useState } from "react";
import type { ClipView } from "./types";

/** One player at a time. Late events from a stopped sample must not stop its successor. */
export function useAudition(items: ClipView[], active: boolean, warn: (message: string) => void) {
  const player = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState<{ url: string; audio: HTMLAudioElement } | null>(null);

  const stop = useCallback(() => {
    const audio = player.current;
    if (!audio) return;
    player.current = null;
    audio.onended = audio.onerror = null;
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
    setPlaying(null);
  }, []);

  const toggle = useCallback((clip: ClipView) => {
    const same = player.current?.getAttribute("src") === clip.sample;
    stop();
    if (same || !clip.sample) return;
    const audio = new Audio();
    player.current = audio;
    const failed = () => {
      if (player.current !== audio) return;
      stop();
      warn("无法试听 " + clip.sampleName + "，请检查音频文件是否可读或格式是否受支持。");
    };
    audio.onended = () => { if (player.current === audio) stop(); };
    audio.onerror = failed;
    audio.src = clip.sample;
    setPlaying({ url: clip.sample, audio });
    void audio.play().catch(failed);
  }, [stop, warn]);

  useEffect(() => {
    if (playing && (!active || !items.some(c => c.sample === playing.url))) stop();
  }, [items, active, playing, stop]);
  useEffect(() => stop, [stop]);

  return { playing, toggle, stop };
}
