export async function request(path, { method = "GET", body, signal } = {}) {
  const json = body !== undefined && !(body instanceof FormData);
  let response;
  try {
    response = await fetch("/api" + path, {
      method,
      signal,
      credentials: "same-origin",
      cache: "no-store",
      headers: json ? { "Content-Type": "application/json" } : {},
      body: json ? JSON.stringify(body) : body,
    });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw Error("Sunucuya bağlanılamadı. Bağlantıyı kontrol edin.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    if (response.status === 401 && data?.code !== "invalid_credentials")
      window.dispatchEvent(new Event("session-lost"));
    throw Object.assign(
      Error(data?.message || "API yanıtı alınamadı. Sunucuyu kontrol edin."),
      { status: response.status, data },
    );
  }
  return data;
}
export function query(params) {
  return (
    "?" +
    new URLSearchParams(
      Object.entries(params).filter(([, v]) => v != null && v !== ""),
    )
  );
}
export const ready = (s) => ["completed", "completed_with_errors"].includes(s);
export const statusText = {
  pending: "Analiz sırada",
  running: "Analiz sürüyor",
  completed: "Analiz tamamlandı",
  completed_with_errors:
    "Bazı analizler eksik. Mevcut sonuçları inceleyebilirsiniz.",
  failed: "Analiz başarısız",
};
