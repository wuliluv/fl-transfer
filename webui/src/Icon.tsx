import appIcon from "../../packaging/icon.png";

const paths = {
  folder: "M3 5.5A1.5 1.5 0 0 1 4.5 4h5L12 7h7.5A1.5 1.5 0 0 1 21 8.5V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 10h18",
  open: "M3 17V6a2 2 0 0 1 2-2h4l3 3h6a2 2 0 0 1 2 2M3 18l2.5-7H22l-2.7 8a1.5 1.5 0 0 1-1.4 1H4.5C3 20 2.7 19 3 18Z",
  plus: "M12 5v14M5 12h14",
  library: "M3 4v16M8 4v16M13 5l4-1 4 15-4 1z",
  star: "m12 2.6 2.95 6.07 6.7.95-4.83 4.72 1.13 6.65L12 17.84l-5.95 3.15 1.13-6.65-4.83-4.72 6.7-.95z",
  all: "M3.5 3.5h6.4v6.4H3.5zM14.1 3.5h6.4v6.4h-6.4zM3.5 14.1h6.4v6.4H3.5zM14.1 14.1h6.4v6.4h-6.4z",
  notes: "M8.5 16.5V6L20 3.5V15M8.5 10 20 7.5M8.5 16.5a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0ZM20 15a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0Z",
  play: "M6 4.8v14.4a1 1 0 0 0 1.53.85l11.5-7.2a1 1 0 0 0 0-1.7L7.53 3.95A1 1 0 0 0 6 4.8Z",
  stop: "M6 5h12a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Z",
  wave: "M2 10v4M6 7v10M10 3v18M14 6v12M18 8v8M22 10v4",
  automation: "M5 16.2 10.6 8m3.6-.3 4.6 5.1M6 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0Zm8.4-12a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM22 14.5a2 2 0 1 1-4 0 2 2 0 1 1 4 0Z",
  mixer: "M5 3v9m0 4v5M12 3v3m0 4v11M19 3v11m0 4v3M3 12h4v4H3zM10 6h4v4h-4zM17 14h4v4h-4z",
  plugin: "M8.5 3v5m7-5v5M6 8h12v3.8a6 6 0 0 1-12 0ZM12 18v3",
  search: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0Zm-2.2 5.3L21 21",
  refresh: "M20.3 10a8.5 8.5 0 1 0-.4 5.3M20.5 4v6h-6",
  export: "M12 3v11m-4-4 4 4 4-4M4 14v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4",
  send: "M3 10.8 21.4 3 14 21l-3.3-7.1zM10.7 13.9 21 3.5",
  merge: "M5 20v-3c0-5 7-5 7-10V3m7 17v-3c0-5-7-5-7-10M8 7l4-4 4 4",
  close: "M5 5l14 14M19 5 5 19",
  minimize: "M4 12h16",
  pin: "M8 3h8M9 3v5.6c0 1.1-.5 2.1-1.4 2.9L5 14v1h14v-1l-2.6-2.5A3.9 3.9 0 0 1 15 8.6V3M12 15v6",
  maximize: "M5 5h14v14H5z",
  restore: "M8 8V4h12v12h-4M4 8h12v12H4z",
  check: "M4 12.5 9.5 18 20 6.5",
  next: "m9 5 7 7-7 7",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  copy: "M9 9h11v12H9zM15 6V3H4v12h2",
  journal: "M5 3h14a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1ZM8 8h8M8 12h8M8 16h4",
  file: "M13 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V10ZM13 3v7h7M8 14h8M8 17.5h5",
  warning: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7.5v5.2M12 16h.01",
  drag: "M8.7 5h.01M15.3 5h.01M8.7 12h.01M15.3 12h.01M8.7 19h.01M15.3 19h.01",
  panel: "M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1Zm6 0v16",
  pointer: "m4 3 6 17 2.5-7.5L20 10ZM13 13l7 7",
  routes: "M5 3a2.5 2.5 0 1 0 0 5 2.5 2.5 0 1 0 0-5ZM19 3a2.5 2.5 0 1 0 0 5 2.5 2.5 0 1 0 0-5ZM12 16a2.5 2.5 0 1 0 0 5 2.5 2.5 0 1 0 0-5ZM5 8v1c0 3 2 3 4 3h6c2 0 4 0 4-3V8m-7 4v4",
  link: "M8 16l8-8m-5.5-.5 2-2a4.25 4.25 0 1 1 6 6l-2 2m-9-3-2 2a4.25 4.25 0 1 0 6 6l2-2",
} as const;

export type Symbol = keyof typeof paths;

export default function Icon({ name, size = 18, filled = false }: { name: Symbol; size?: number; filled?: boolean }) {
  return <svg className="icon" width={size} height={size} viewBox="0 0 24 24" stroke="currentColor"
    strokeWidth={name === "drag" ? 3.2 : 1.75} fill={filled ? "currentColor" : "none"}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>;
}

export function Brand() {
  return <img className="brand-icon" width="32" height="32" src={appIcon} alt="" draggable={false}/>;
}
