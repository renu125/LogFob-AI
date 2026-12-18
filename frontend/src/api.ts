// In production, Flask serves both the UI and API from the same origin.
// Locally, Vite continues to call the Flask development server on port 5000.
const browserHost = typeof window !== "undefined" ? window.location.hostname : "127.0.0.1";
const isLocalHost = browserHost === "localhost" || browserHost === "127.0.0.1";
const localApiBase = `${typeof window !== "undefined" ? window.location.protocol : "http:"}//${browserHost || "127.0.0.1"}:5000/api`;
export const API_BASE = isLocalHost ? localApiBase : "/api";

export async function api<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(
    `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`,
    { ...init, credentials: "include" },
  );
  const contentType = response.headers.get("content-type") || "";
  let payload: any = null;
  if (contentType.includes("application/json")) {
    payload = await response.json();
  } else if (!response.ok) {
    payload = { error: await response.text() };
  }
  if (!response.ok) {
    throw new Error(payload?.error || payload?.message || `Request failed (${response.status})`);
  }
  return (contentType.includes("application/json") ? payload : response) as T;
}

export const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});
