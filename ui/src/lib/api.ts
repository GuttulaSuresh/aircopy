// Thin client for the agent's localhost API.
export type Meta = {
  kind: string;
  size: number;
  summary: string;
  digest?: string;
  has_html?: boolean;
  file_count?: number;
};

export type TrustedDevice = {
  device_id: string;
  name: string;
  platform: string;
  host: string;
  port: number;
  fingerprint: string;
  safety_number: string;
  online: boolean;
  paired_at: number;
};

export type NearbyDevice = { device_id: string; name: string; platform: string; host: string; port: number; fingerprint: string };

export type Settings = {
  device_id: string;
  device_name: string;
  peer_port: number;
  local_port: number;
  theme: "light" | "dark" | "system";
  gestures: {
    bindings: Record<string, string>;
    min_confidence: number;
    detection_confidence: number;
    stable_frames: number;
    cooldown_s: number;
    pinch_threshold: number;
    release_requires_closed_first: boolean;
    closed_memory_s: number;
    swipe_min_speed: number;
    camera_index: number;
    mirror_preview: boolean;
  };
  transfer: {
    auto_copy_selection: boolean;
    auto_paste: boolean;
    offer_ttl_s: number;
    inline_limit_bytes: number;
    max_transfer_mb: number;
    receive_dir: string;
  };
  edge: {
    enabled: boolean;
    layout: Record<Edge, string>;
    margin_px: number;
    drag_threshold_px: number;
    hotkeys: boolean;
    clipboard_sync: boolean;
    sync_max_kb: number;
  };
  privacy: {
    keep_history: boolean;
    history_ttl_s: number;
    history_store_previews: boolean;
    confirm_sensitive: boolean;
    camera_enabled: boolean;
    show_overlay: boolean;
  };
};

export type Edge = "left" | "right" | "top" | "bottom";
export const EDGES: Edge[] = ["left", "right", "top", "bottom"];

export type EdgeStatus = { running: boolean; drop_panel?: string; hooks?: string; shortcuts?: string; notes: string[]; screen?: number[] };

export type HistoryEntry = { id: string; direction: string; kind: string; summary: string; size: number; peer: string; status: string; sensitive: boolean; ts: number };

export type CameraStatus = { running: boolean; error?: string | null; fps?: number; hand?: boolean; gesture?: string; confidence?: number };

export type State = {
  device: { device_id: string; name: string; fingerprint: string; ip: string; peer_port: number; platform: string };
  capabilities: {
    clipboard_backend: string;
    clipboard_formats: string[];
    keystrokes: boolean;
    keystrokes_note: string;
    camera_available: boolean;
    discovery_error: string | null;
    relay: { url: string; connected: boolean } | null;
    overlay: boolean;
    edge: EdgeStatus;
  };
  camera: CameraStatus;
  devices: { trusted: TrustedDevice[]; nearby: NearbyDevice[] };
  transfer: {
    holding: { offer_id: string; meta: Meta; expires_in: number } | null;
    incoming: { offer_id: string; meta: Meta; source: string; expires_in: number } | null;
    pending_confirm: { kinds: string[]; meta: Meta } | null;
  };
  pairing: { code: string; uri: string; expires_at: number } | null;
  settings: Settings;
  history: HistoryEntry[];
  dev: boolean;
  time: number;
};

export type AgentEvent = { type: string; ts: number; [k: string]: unknown };

export class ApiError extends Error {}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: { "X-AirCopy": "1", ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError((data as { detail?: string }).detail ?? `Request failed (${res.status})`);
  return data as T;
}

export const api = {
  state: () => call<State>("GET", "/api/state"),
  grab: () => call<{ ok: boolean; reason?: string }>("POST", "/api/grab"),
  drop: () => call<{ ok: boolean; reason?: string }>("POST", "/api/drop"),
  cancel: () => call("POST", "/api/cancel"),
  confirm: (accept: boolean) => call("POST", "/api/confirm", { accept }),
  sendTo: (id: string) => call<{ reached: string[] }>("POST", `/api/send/${id}`),
  openPairing: () => call<{ code: string; uri: string; expires_at: number; host: string; port: number }>("POST", "/api/pair/open"),
  closePairing: () => call("POST", "/api/pair/close"),
  join: (body: { host?: string; port?: number; code?: string; uri?: string }) =>
    call<{ name: string; safety_number: string; fingerprint: string }>("POST", "/api/pair/join", body),
  scan: () => call<{ name: string; safety_number: string }>("POST", "/api/pair/scan"),
  unpair: (id: string) => call("DELETE", `/api/devices/${id}`),
  patchSettings: (patch: unknown) => call<Settings>("PATCH", "/api/settings", patch),
  camera: (enabled: boolean) => call("POST", "/api/camera", { enabled }),
  clearHistory: () => call("DELETE", "/api/history"),
  sendEdge: (edge: Edge) => call<{ ok: boolean; reached: string[] }>("POST", `/api/send-edge/${edge}`),
  simulate: (gesture: string, after_closed = true) => call("POST", "/api/debug/gesture", { gesture, after_closed }),
  setDemoClipboard: (text: string) => call("POST", "/api/debug/clipboard", { text }),
};

export function connectEvents(onEvent: (e: AgentEvent) => void, onOpen: (open: boolean) => void): () => void {
  let ws: WebSocket | null = null;
  let stopped = false;
  let retry: number | undefined;
  const open = () => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/api/events`);
    ws.onopen = () => onOpen(true);
    ws.onmessage = (m) => {
      try {
        onEvent(JSON.parse(m.data));
      } catch {
        /* ignore malformed frames */
      }
    };
    ws.onclose = () => {
      onOpen(false);
      if (!stopped) retry = window.setTimeout(open, 1500);
    };
  };
  open();
  return () => {
    stopped = true;
    window.clearTimeout(retry);
    ws?.close();
  };
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(2)} GB`;
}

export const KIND_LABEL: Record<string, string> = {
  text: "Text",
  url: "Link",
  code: "Code",
  rich_text: "Formatted text",
  image: "Image",
  files: "Files",
};
