export interface ProjectView {
  path: string;
  name: string;
  folder: string;
  size: number;
  mtime: number;
  missing: boolean;
  stars: number;
  open: boolean;
}

export interface ClipView {
  key: string;
  kind: "pattern" | "audio" | "plugin" | "other";
  name: string;
  detail: string;
  color: [number, number, number] | null;
  enabled: boolean;
  whyNot: string;
  notes: number[];
  length: number;
  automation: boolean;
  sample: string;
  sampleName: string;
  starred: boolean;
}

export interface InsertSlot {
  index: number;
  label: string;
  plugin?: string;
}

export interface InsertView {
  color?: [number, number, number] | null;
  number: number;
  name: string;
  label: string;
  channels: number;
  detail: string;
  slots: InsertSlot[];
}

export interface FavoriteView {
  path: string;
  key: string;
  name: string;
  kind: string;
  project: string;
  isPattern: boolean;
  label: string;
  exists: boolean;
}

export interface OpenedProject {
  ok: boolean;
  error?: string;
  path: string;
  name: string;
  summary: string;
  channelCount: number;
  patternCount: number;
  clips: ClipView[];
  mixer: InsertView[];
}

export interface WaveView {
  columns: number[];
  seconds: number;
}

export interface SendResult {
  ok: boolean;
  cancelled?: boolean;
  error?: string;
  /** Set when FL holds a project we cannot find on disk: its file name, for the picker. */
  needPath?: string;
  files?: string[];
  path?: string;
  channels?: number;
  patterns?: number;
  missing?: string[];
}

/** 一次性把混音台每条轨道写成 .fst 的结果。 */
export interface ExportResult {
  ok: boolean;
  folder: string;
  count: number;
  reused?: boolean;
  failures: string[];
  error?: string;
}
