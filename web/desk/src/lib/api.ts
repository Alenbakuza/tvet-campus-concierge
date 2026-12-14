/** API client for /api/v1/concierge with problem+json errors (section 7.2). */

export const API = "/api/v1/concierge";

export type Problem = {
  status: number;
  code: string;
  title: string;
  detail?: string;
  errors?: { field: string; code: string; message: string }[];
  [k: string]: unknown;
};

export class ApiError extends Error {
  constructor(public problem: Problem) {
    super(problem.detail ?? problem.title);
  }
  get code() {
    return this.problem.code;
  }
  get status() {
    return this.problem.status;
  }
}

const TOKEN_KEY = "concierge.desk.token";
const USER_KEY = "concierge.desk.user";

export type SessionUser = { id: string; name: string; roles: string[]; kind: string };

export const session = {
  token(): string | null {
    try {
      return localStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  },
  user(): SessionUser | null {
    try {
      const raw = localStorage.getItem(USER_KEY);
      return raw ? (JSON.parse(raw) as SessionUser) : null;
    } catch {
      return null;
    }
  },
  set(token: string, user: SessionUser) {
    try {
      localStorage.setItem(TOKEN_KEY, token);
      localStorage.setItem(USER_KEY, JSON.stringify(user));
    } catch {
      /* private mode: session lasts for this tab only */
    }
    memory = { token, user };
  },
  clear() {
    try {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(USER_KEY);
    } catch {
      /* ignore */
    }
    memory = null;
  },
};
let memory: { token: string; user: SessionUser } | null = null;

function currentToken(): string | null {
  return session.token() ?? memory?.token ?? null;
}

export async function api<T = unknown>(
  path: string,
  init: { method?: string; body?: unknown; headers?: Record<string, string>; query?: Record<string, unknown> } = {},
): Promise<T> {
  const url = new URL(API + path, window.location.origin);
  for (const [k, v] of Object.entries(init.query ?? {})) {
    if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  }
  const headers: Record<string, string> = { Accept: "application/json", ...(init.headers ?? {}) };
  const token = currentToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(url, { method: init.method ?? "GET", headers, body: init.body !== undefined ? JSON.stringify(init.body) : undefined });
  } catch {
    throw new ApiError({ status: 0, code: "NETWORK", title: "Cannot reach the server", detail: "Check your connection and try again." });
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    if (res.status === 401) {
      session.clear();
      if (!window.location.pathname.startsWith("/login")) window.location.assign("/login");
    }
    throw new ApiError((data as Problem) ?? { status: res.status, code: "HTTP_ERROR", title: res.statusText });
  }
  return data as T;
}

/** Server-sent events with automatic reconnect; returns a close function. */
export function subscribe(
  path: string,
  onEvent: (type: string, data: Record<string, unknown>) => void,
  onState: (connected: boolean) => void,
): () => void {
  let es: EventSource | null = null;
  let closed = false;
  let retry = 1000;
  const open = () => {
    const token = currentToken();
    const url = new URL(API + path, window.location.origin);
    if (token) url.searchParams.set("access_token", token);
    es = new EventSource(url);
    es.onopen = () => {
      retry = 1000;
      onState(true);
    };
    es.onerror = () => {
      onState(false);
      es?.close();
      if (!closed) setTimeout(open, (retry = Math.min(retry * 2, 15000)));
    };
    const handler = (e: MessageEvent) => {
      try {
        onEvent(e.type, JSON.parse(e.data));
      } catch {
        /* ignore malformed event */
      }
    };
    for (const t of ["ticket.created", "ticket.updated", "ticket.assigned", "message", "lock", "presence",
      "supervisor.alert", "conversation.waiting", "conversation.message"]) {
      es.addEventListener(t, handler as EventListener);
    }
  };
  open();
  return () => {
    closed = true;
    es?.close();
  };
}
