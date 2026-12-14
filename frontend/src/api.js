const BASE = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");

async function request(path, options) {
  let res;
  try {
    res = await fetch(`${BASE}${path}`, options);
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw Object.assign(new Error("Cannot reach the server. Check your connection and that the backend is running."), { network: true });
  }
  let data = null;
  try { data = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) {
    const fallback = res.status === 429 ? "Too many requests. Please wait a moment." : `Request failed (${res.status}).`;
    throw Object.assign(new Error(data?.error || fallback), { fields: data?.fields, status: res.status, retryAfter: data?.retry_after });
  }
  return data;
}

export const getHealth = (signal) => request("/api/health/", { signal });
export const searchPlaces = (q, signal) => request(`/api/geocode/?q=${encodeURIComponent(q)}`, { signal });
export const analyzeTrip = (payload, signal) =>
  request("/api/analyze/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), signal });
