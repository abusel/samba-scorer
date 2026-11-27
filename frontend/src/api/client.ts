import type { ApiErrorBody } from "./types";

/**
 * Same origin in dev (Vite proxies /api); in production, the API's own URL, e.g. the Railway
 * service. A value without a scheme ("x.up.railway.app") would be treated as a path on this
 * site, so https:// is added.
 */
function apiOrigin(raw: string | undefined): string {
  const v = (raw ?? "").trim().replace(/\/+$/, "");
  if (!v) return "";
  return /^https?:\/\//.test(v) ? v : `https://${v}`;
}
const BASE = `${apiOrigin(import.meta.env.VITE_API_URL)}/api/v1`;
const TOKEN_KEY = "samba.token";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: unknown,
  ) {
    super(message);
  }
}

export const tokenStore = {
  get: (): string | null => {
    try {
      return localStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  },
  set: (token: string | null) => {
    try {
      if (token) localStorage.setItem(TOKEN_KEY, token);
      else localStorage.removeItem(TOKEN_KEY);
    } catch {
      /* private mode: session-only auth */
    }
  },
};

/** fetch wrapper: bearer auth + the backend's `{error:{...}}` envelope. */
export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");

  let res: Response;
  try {
    res = await fetch(BASE + path, { ...init, headers });
  } catch {
    throw new ApiError(0, "network_error", "Couldn't reach the server. Check your connection and try again.");
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as (ApiErrorBody & { detail?: unknown }) | null;
    // FastAPI's own request validation errors come back as {"detail": [...]}, not our envelope.
    const message = body?.error?.message ?? (body?.detail ? "Some of the details aren't valid." : null);
    throw new ApiError(res.status, body?.error?.code ?? "request_failed", message ?? `Request failed (${res.status})`, body?.error?.details);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}
