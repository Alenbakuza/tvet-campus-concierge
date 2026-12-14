/** API client for the student app: problem+json errors, access token refresh, idempotency keys, SSE. */
import { wipeOffline } from "./offline";

export const API = "/api/v1/concierge";

export type Problem = { status: number; code: string; title: string; detail?: string; errors?: { field: string; code: string; message: string }[] };

export class ApiError extends Error {
  constructor(public problem: Problem) {
    super(problem.errors?.[0]?.message ?? problem.detail ?? problem.title);
  }
  get code() {
    return this.problem.code;
  }
  get status() {
    return this.problem.status;
  }
}

const KEY = "concierge.student.session";
type Session = { access: string; refresh: string; expiresAt: number };
let memory: Session | null = null;
const listeners = new Set<() => void>();

export const session = {
  get(): Session | null {
    if (memory) return memory;
    try {
      const raw = localStorage.getItem(KEY);
      memory = raw ? (JSON.parse(raw) as Session) : null;
    } catch {
      memory = null;
    }
    return memory;
  },
  set(t: { access_token: string; refresh_token: string; expires_in: number }) {
    memory = { access: t.access_token, refresh: t.refresh_token, expiresAt: Date.now() + t.expires_in * 1000 };
    try {
      localStorage.setItem(KEY, JSON.stringify(memory));
    } catch {
      /* private mode: this tab only */
    }
    listeners.forEach((f) => f());
  },
  async clear() {
    memory = null;
    try {
      localStorage.removeItem(KEY);
    } catch {
      /* ignore */
    }
    await wipeOffline(); // section 9.3: offline stores are wiped on sign-out
    listeners.forEach((f) => f());
  },
  subscribe(f: () => void) {
    listeners.add(f);
    return () => {
      listeners.delete(f);
    };
  },
};

let refreshing: Promise<boolean> | null = null;

async function refresh(): Promise<boolean> {
  const s = session.get();
  if (!s) return false;
  refreshing ??= fetch(`${API}/identity/token/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: s.refresh }),
  })
    .then(async (r) => {
      if (!r.ok) return false;
      session.set(await r.json());
      return true;
    })
    .catch(() => false)
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

export async function token(): Promise<string | null> {
  const s = session.get();
  if (!s) return null;
  if (s.expiresAt - Date.now() < 60_000) await refresh();
  return session.get()?.access ?? null;
}

type Init = { method?: string; body?: unknown; headers?: Record<string, string>; query?: Record<string, unknown>; form?: FormData };

export async function api<T = unknown>(path: string, init: Init = {}, retried = false): Promise<T> {
  const url = new URL(API + path, window.location.origin);
  for (const [k, v] of Object.entries(init.query ?? {})) if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  const headers: Record<string, string> = { Accept: "application/json", ...(init.headers ?? {}) };
  const t = await token();
  if (t) headers.Authorization = `Bearer ${t}`;
  let body: BodyInit | undefined;
  if (init.form) body = init.form;
  else if (init.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(init.body);
  }
  let res: Response;
  try {
    res = await fetch(url, { method: init.method ?? "GET", headers, body });
  } catch {
    throw new ApiError({ status: 0, code: "OFFLINE", title: "You are offline. We will try again when you are connected." });
  }
  if (res.status === 401 && !retried && session.get()) {
    if (await refresh()) return api<T>(path, init, true);
    await session.clear();
  }
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  const data = type.includes("json") ? await res.json() : await res.text();
  if (!res.ok) {
    throw new ApiError(typeof data === "object" ? (data as Problem) : { status: res.status, code: "ERROR", title: String(data) });
  }
  return data as T;
}

/** Download a file with the access token and hand it to the browser. */
export async function download(path: string, filename: string) {
  const t = await token();
  const res = await fetch(API + path, { headers: t ? { Authorization: `Bearer ${t}` } : {} });
  if (!res.ok) throw new ApiError({ status: res.status, code: "DOWNLOAD_FAILED", title: "The download failed. Please try again." });
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

export function newKey(): string {
  return crypto.randomUUID();
}

/**
 * Server-sent events with reconnect. If the stream keeps failing (a proxy blocks SSE), callers fall back to
 * polling every 5 seconds (section 7.5) through `onState(false)`.
 */
export function subscribe(onEvent: (type: string, data: Record<string, unknown>) => void, onState: (ok: boolean) => void): () => void {
  let es: EventSource | null = null;
  let closed = false;
  let delay = 1000;
  const open = async () => {
    const t = await token();
    if (closed || !t) return;
    const url = new URL(`${API}/me/conversations/stream`, window.location.origin);
    url.searchParams.set("access_token", t);
    es = new EventSource(url);
    es.onopen = () => {
      delay = 1000;
      onState(true);
    };
    es.onerror = () => {
      onState(false);
      es?.close();
      if (!closed) setTimeout(open, (delay = Math.min(delay * 2, 20_000)));
    };
    for (const type of ["message", "notification", "appointment", "document_request", "survey", "ticket"]) {
      es.addEventListener(type, (e) => {
        try {
          onEvent(type, JSON.parse((e as MessageEvent).data));
        } catch {
          /* ignore malformed */
        }
      });
    }
  };
  void open();
  return () => {
    closed = true;
    es?.close();
  };
}
