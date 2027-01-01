import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { Bridge, UpdateProgress } from "./api";
import Icon, { Brand } from "./Icon";

type Props = {
  api: Bridge;
  mac: boolean;
  disabled: boolean;
  say: (text: string, kind?: "info" | "ok" | "warn") => void;
  run: (message: string, action: () => Promise<void>) => Promise<void>;
};
type Release = Awaited<ReturnType<Bridge["check_update"]>>;

function ProgressDialog({ api, current, tag }: { api: Bridge; current: string; tag: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [progress, setProgress] = useState<UpdateProgress>({ phase: "checking" });
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    const host = dialog.current!;
    host.showModal();
    let active = true;
    let timer: number;
    async function poll() {
      const next = await api.update_progress().catch(() => null);
      if (!active) return;
      if (next && next.phase !== "idle") setProgress(next);
      timer = window.setTimeout(poll, 150);
    }
    void poll();
    return () => { active = false; window.clearTimeout(timer); host.close(); };
  }, [api]);

  const installing = progress.phase === "installing";
  const cancel = async () => {
    if (installing || cancelling) return;
    setCancelling(true);
    if (!await api.cancel_update().catch(() => false)) setCancelling(false);
  };
  const { received = 0, total = 0 } = progress;
  const percent = installing ? 100 : total ? Math.min(100, Math.floor(received * 100 / total)) : undefined;
  const status = installing ? "校验通过，正在启动安装程序…" : cancelling ? "正在取消…" :
    progress.phase === "downloading" ? "正在下载安装包" : "正在核对发布版本…";
  const mb = (bytes: number) => (bytes / 1048576).toFixed(1);

  return createPortal(<dialog ref={dialog} className="update-dialog" aria-labelledby="update-title"
      onCancel={e => { e.preventDefault(); void cancel(); }} onKeyDown={e => e.stopPropagation()}>
    <div className="update-heading"><Brand/><div>
      <strong id="update-title">更新 FL Transfer</strong>
      <span>v{current} <span aria-hidden="true">→</span> {tag}</span>
    </div></div>
    <div className="update-meter"><span role="status">{status}</span>
      <b>{percent !== undefined ? percent + "%" : received ? mb(received) + " MB" : ""}</b>
    </div>
    <progress max={100} value={percent} aria-label="更新进度"/>
    <p>安装后会自动重启 FL Transfer，保留设置和收藏。</p>
    <div className="update-actions">
      <span>{received > 0 && total > 0 ? mb(received) + " / " + mb(total) + " MB" : ""}</span>
      <button className="secondary" onClick={() => void cancel()} disabled={installing || cancelling}>取消</button>
    </div>
  </dialog>, document.body);
}

export default function ReleaseButton({ api, mac, disabled, say, run }: Props) {
  const [release, setRelease] = useState<Release>();
  const [installing, setInstalling] = useState(false);
  const [checking, setChecking] = useState(false);
  const pending = useRef(false);
  const check = useCallback(async (manual: boolean) => {
    if (pending.current) return;
    pending.current = true;
    setChecking(true);
    try {
      const next = await api.check_update();
      setRelease(prev => next.error && prev?.available ? prev : next);
      if (next.installed === "ok") say("已更新到 v" + next.current, "ok");
      else if (next.installed === "failed") say("安装未完成，已返回 v" + next.current + "，请重试。", "warn");
      else if (manual && !next.available) {
        say(next.error || "当前已是最新版本 · v" + next.current, next.error ? "warn" : "ok");
      }
    } catch {
      if (manual) say("暂时无法检查更新，请稍后重试。", "warn");
    } finally {
      pending.current = false;
      setChecking(false);
    }
  }, [api, say]);

  useEffect(() => {
    const start = window.setTimeout(() => void check(false), 1200);
    const timer = window.setInterval(() => void check(false), 6 * 60 * 60 * 1000);
    return () => { window.clearTimeout(start); window.clearInterval(timer); };
  }, [check]);

  const tag = release?.available;
  const label = tag ? (mac ? "打开 " + tag + " 的 Mac 下载页" : "下载并安装 " + tag + "，完成后自动重启 FL Transfer") :
    checking ? "正在检查更新" : "检查更新";
  const click = () => {
    if (pending.current || disabled) return;
    if (!tag) { void check(true); return; }
    if (mac) {
      void run("正在打开 Mac 下载页…", async () => {
        if (!await api.open_release(tag)) say("无法打开下载页，请前往 GitHub Releases。", "warn");
      });
      return;
    }
    void run("正在更新 FL Transfer…", async () => {
      pending.current = true;
      setInstalling(true);
      try {
        const result = await api.install_update(tag);
        if (result.cancelled) say("已取消更新");
        else if (!result.ok) say(result.error || "更新未完成，请重试。", "warn");
        if (!result.ok && !result.cancelled) {
          setInstalling(false);
          pending.current = false;
          window.setTimeout(() => void check(false), 0);
        }
      } finally {
        pending.current = false;
        setInstalling(false);
      }
    });
  };

  return <>
    <button className={"release-btn" + (tag ? " available" : "")} title={label}
        aria-label={label} disabled={disabled || checking || installing} onClick={click}>
      {tag ? <><Icon name="export" size={14}/>更新 {tag}</> :
        release ? "v" + release.current : <Icon name="refresh" size={14}/>}
    </button>
    {installing && tag && <ProgressDialog api={api} current={release.current} tag={tag}/>}
  </>;
}
