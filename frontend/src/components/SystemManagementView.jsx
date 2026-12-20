import { useEffect, useState } from "react";
import { request } from "../api/client";
export default function SystemManagementView() {
  const [page, setPage] = useState(1),
    [users, setUsers] = useState(null),
    [settings, setSettings] = useState(null);
  const [busy, setBusy] = useState(false),
    [message, setMessage] = useState(""),
    [error, setError] = useState(""),
    [attempt, retry] = useState(0);
  useEffect(() => {
    const c = new AbortController();
    setUsers(null);
    setError("");
    Promise.all([
      request("/users?page_size=6&page=" + page, { signal: c.signal }),
      request("/settings", { signal: c.signal }),
    ])
      .then(([u, s]) => {
        if (!c.signal.aborted) {
          setUsers(u);
          setSettings((old) => old ?? s);
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e.message);
      });
    return () => c.abort();
  }, [page, attempt]);
  async function save(user) {
    if (busy || user?.is_protected) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      if (user) {
        const next = await request("/users/" + user.user_id + "/status", {
          method: "PATCH",
          body: { status: user.status === "active" ? "inactive" : "active" },
        });
        setUsers({
          ...users,
          items: users.items.map((u) =>
            u.user_id === next.user_id ? next : u,
          ),
        });
        setMessage(next.display_name + " için hesap durumu kaydedildi.");
      } else {
        setSettings(
          await request("/settings", {
            method: "PUT",
            body: {
              ...settings,
              session_timeout_minutes: Number(settings.session_timeout_minutes),
            },
          }),
        );
        setMessage("Ayarlar kaydedildi.");
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section id="systemManagementView" className="space-y-4">
      <h1 className="text-2xl font-bold">Sistem Yönetimi</h1>
      {message && <p role="status">{message}</p>}
      {error && (
        <p role="alert">
          {error} <button onClick={() => retry(attempt + 1)}>Yenile</button>
        </p>
      )}
      {!users && !error && "Yükleniyor…"}
      {users && settings && (
        <div className="grid lg:grid-cols-3 gap-5 items-start">
          <div className="box lg:col-span-2">
            <h2 className="text-lg font-semibold mb-3">Kullanıcı hesapları</h2>
            {users.items.map((u) => (
              <div
                className="flex flex-wrap items-center gap-4 py-4 border-t border-slate-200"
                key={u.user_id}
              >
                <div className="mr-auto">
                  <b>{u.display_name}</b>
                  <p className="text-slate-500">
                    {u.role} · {u.username}
                  </p>
                </div>
                <span>{u.status === "active" ? "Aktif" : "Pasif"}</span>
                <button
                  className="secondary"
                  disabled={busy || u.is_protected}
                  onClick={() => save(u)}
                >
                  {u.is_protected
                    ? "Korumalı"
                    : u.status === "active"
                      ? "Pasife al"
                      : "Etkinleştir"}
                </button>
              </div>
            ))}
            {users.total > 6 && (
              <>
                <button
                  disabled={busy || page === 1}
                  onClick={() => setPage(page - 1)}
                >
                  Önceki
                </button>{" "}
                {page}{" "}
                <button
                  disabled={busy || 6 * page >= users.total}
                  onClick={() => setPage(page + 1)}
                >
                  Sonraki
                </button>
              </>
            )}
          </div>
          <form
            className="box space-y-5"
            onSubmit={(e) => {
              e.preventDefault();
              save();
            }}
          >
            <h2 className="text-lg font-semibold">Sistem ayarları</h2>
            <label className="block">
              Oturum süresi (5–120 dakika)
              <input
                required
                type="number"
                min="5"
                max="120"
                className="field mt-2 w-full"
                disabled={busy}
                value={settings.session_timeout_minutes}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    session_timeout_minutes: e.target.value,
                  })
                }
              />
            </label>
            <label className="block">
              <input
                type="checkbox"
                disabled={busy}
                checked={settings.notifications_enabled}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    notifications_enabled: e.target.checked,
                  })
                }
              />{" "}
              Bildirimleri etkinleştir
            </label>
            <button className="primary" disabled={busy}>
              Ayarları kaydet
            </button>
          </form>
        </div>
      )}
    </section>
  );
}
