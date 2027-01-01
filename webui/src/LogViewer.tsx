import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Bridge, LogEntry, LogSnapshot } from "./api";
import Icon from "./Icon";

const levels = { info: "记录", warn: "提醒", error: "错误" };
const groupKey = (item: LogEntry) => item.session + "/" + item.action;
const line = (item: LogEntry) =>
  [item.time, levels[item.level], item.category, groupKey(item), item.text].join("  ");

async function copyText(dialog: HTMLDialogElement, text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const input = document.createElement("textarea");
    input.value = text;
    input.style.cssText = "position:fixed;left:-10000px";
    dialog.append(input);
    try {
      input.select();
      if (!document.execCommand("copy")) throw new Error("复制失败，请用「导出」保存日志。");
    } finally { input.remove(); }
  }
}

export default function LogViewer({ api, close }: { api: Bridge; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [data, setData] = useState<LogSnapshot>();
  const [query, setQuery] = useState("");
  const [problems, setProblems] = useState(false);
  const [group, setGroup] = useState("");
  const [message, setMessage] = useState("");
  const fail = (e: unknown) => setMessage(e instanceof Error ? e.message : String(e));
  const refresh = useCallback(async () => {
    try {
      const next = await api.logs();
      setData(next);
      setMessage("");
    } catch (e) { fail(e); }
  }, [api]);
  useEffect(() => {
    const host = dialog.current!;
    host.showModal();
    void refresh();
    return () => host.close();
  }, [refresh]);
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (data?.rows || []).filter(row => (!group || groupKey(row) === group) &&
      (!problems || row.level !== "info") && (!q || line(row).toLowerCase().includes(q)));
  }, [data, group, problems, query]);
  function trace(row: LogEntry) {
    setGroup(groupKey(row)); setQuery(""); setProblems(false); setMessage("");
  }
  async function act(action: "copy" | "export" | "folder") {
    try {
      if (action === "folder") {
        const result = await api.open_log_folder();
        setMessage(result.error || "");
        return;
      }
      const platform = /^Mac/.test(navigator.platform) ? "macOS" : "Windows";
      const text = "FL Transfer " + data!.version + " · " + platform + "\n" + rows.slice().reverse().map(line).join("\n");
      if (action === "copy") {
        await copyText(dialog.current!, text);
        setMessage("已复制 " + rows.length + " 条日志");
      } else {
        const result = await api.export_logs(text);
        setMessage(result.ok ? "已导出到 " + result.path : result.error || "");
      }
    } catch (e) { fail(e); }
  }
  const note = message || (data?.volatile ? "部分记录仅保存在内存中，请在退出前复制或导出。" :
    "日志仅保存在本机，分享前请检查文件名和路径。");
  return <dialog ref={dialog} className="log-viewer" aria-labelledby="log-title" onCancel={close}
      onClick={e => { if (e.target === dialog.current) close(); }}>
    <div className="log-panel">
      <div className="log-head">
        <Icon name="journal" size={21}/>
        <h2 id="log-title">操作日志</h2>
        <small>{data && "v" + data.version + "  ·  最近 " + data.rows.length + " 条"}</small>
        <div className="spacer"/>
        <button className="icon-btn" title="刷新日志" onClick={refresh}><Icon name="refresh" size={16}/></button>
        <button className="icon-btn" title="关闭日志 (Esc)" onClick={close}><Icon name="close" size={16}/></button>
      </div>
      <div className="log-filter">
        <label><Icon name="search" size={16}/><input placeholder="搜索工程、素材或报错" aria-label="搜索日志"
          value={query} onChange={e => { setQuery(e.target.value); setMessage(""); }}/></label>
        {group && <button onClick={() => setGroup("")} title="取消操作筛选">操作 #{group.split("/")[1]} <Icon name="close" size={12}/></button>}
        <button aria-pressed={problems} onClick={() => { setProblems(!problems); setMessage(""); }}>
          <Icon name="warning" size={15}/>仅看异常
        </button>
      </div>
      <div className="log-list" role="list" aria-label="日志记录">
        {rows.map((row, index) => <div key={row.time + row.session + index} role="listitem" className={"log-entry " + row.level}>
          <time title={row.time}>{row.time.slice(5, 10)} {row.time.slice(11, 19)}</time>
          <span className="log-cat" title={levels[row.level]}><i/>{row.category}</span>
          <details>
            <summary className="ellipsis" title="点击查看详情">{row.text}</summary>
            <pre>{row.time}  ·  会话 {row.session}</pre>
          </details>
          {row.action && <button onClick={() => trace(row)} title="只看这次操作的完整过程">#{row.action}</button>}
        </div>)}
        {!rows.length && <p>{data ? "没有符合条件的记录" : "正在读取日志…"}</p>}
      </div>
      <div className="log-actions">
        <button title={data?.folder} onClick={() => act("folder")}><Icon name="folder" size={16}/>打开日志目录</button>
        <div className="spacer"/>
        <button disabled={!rows.length} onClick={() => act("export")}><Icon name="export" size={16}/>导出</button>
        <button disabled={!rows.length} onClick={() => act("copy")}><Icon name="copy" size={16}/>复制 {rows.length} 条</button>
      </div>
      <div className="log-note ellipsis" role="status" title={note}>{note}</div>
    </div>
  </dialog>;
}
