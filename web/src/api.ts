/* REST + WebSocket client.
   URLs are always built from window.location.hostname (never localhost) so a
   phone on the LAN reaches the laptop backend. Run uvicorn with --host 0.0.0.0. */

const HOST = window.location.hostname;

export const API_BASE = `http://${HOST}:8000`;
export const WS_URL = `ws://${HOST}:8000/ws`;

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`POST ${path} failed: ${res.status}`);
  return (await res.json()) as T;
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`);
  if (!res.ok) throw new Error(`GET ${path} failed: ${res.status}`);
  return (await res.json()) as T;
}
