import { useEffect, useState } from "react";
import { request, ready, statusText } from "./api/client";
import Header from "./components/Header";
import SubscribersView from "./components/SubscribersView";
import DataUploadView from "./components/DataUploadView";
import InterventionsView from "./components/InterventionsView";
import SystemManagementView from "./components/SystemManagementView";

export default function App() {
  const [user, setUser] = useState(null),
    [busy, setBusy] = useState(true),
    [error, setError] = useState("");
  useEffect(() => {
    const c = new AbortController();
    function reset() {
      setUser(null);
      setError("Oturum sona erdi. Yeniden giriş yapın.");
    }
    window.addEventListener("session-lost", reset);
    request("/session", { signal: c.signal })
      .then((u) => {
        if (!c.signal.aborted) setUser(u);
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e.status === 401 ? "" : e.message);
      })
      .finally(() => {
        if (!c.signal.aborted) setBusy(false);
      });
    return () => {
      c.abort();
      window.removeEventListener("session-lost", reset);
    };
  }, []);
  async function auth(event) {
    event.preventDefault();
    if (busy) return;
    const body = user
      ? undefined
      : Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError("");
    try {
      const result = await request("/session", {
        method: user ? "DELETE" : "POST",
        body,
      });
      setUser(user ? null : result);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  if (!user)
    return (
      <main className="flex-1 grid place-items-center p-5 overflow-auto">
        <form onSubmit={auth} className="box w-full max-w-sm space-y-5">
          <div className="bg-brand-900 text-white rounded-lg w-10 h-10 grid place-items-center font-bold">
            X
          </div>
          <h1 className="text-2xl font-bold">Abone Kayıp Analizi</h1>
          <label className="block">
            Kullanıcı adı
            <input
              className="field mt-1 w-full"
              name="username"
              autoComplete="username"
              required
            />
          </label>
          <label className="block">
            Parola
            <input
              className="field mt-1 w-full"
              name="password"
              type="password"
              autoComplete="current-password"
              required
            />
          </label>
          {error && <p role="alert">{error}</p>}
          <button disabled={busy} className="primary w-full">
            {busy ? "Oturum kontrol ediliyor…" : "Giriş yap"}
          </button>
        </form>
      </main>
    );
  return (
    <Workspace key={user.user_id} user={user} logout={auth} error={error} />
  );
}

function Workspace({ user, logout, error }) {
  const [id, setId] = useState(null);
const [tab, setTab] = useState("dataUpload");
const [loadingLatest, setLoadingLatest] = useState(true);
const [latestError, setLatestError] = useState("");
const [latestAttempt, retryLatest] = useState(0);
  const [job, setJob] = useState(null),
    [problem, setProblem] = useState(""),
    [attempt, retry] = useState(0);
  const admin = user.role === "Sistem Yöneticisi";

useEffect(() => {
  const c = new AbortController();

  setLoadingLatest(true);
  setLatestError("");

  request("/analyses/latest", { signal: c.signal })
    .then((data) => {
      if (c.signal.aborted) return;

      if (data.analysis_id !== null) {
        setId(data.analysis_id);
        setTab("subscribers");
      }
    })
    .catch((e) => {
      if (!c.signal.aborted) setLatestError(e.message);
    })
    .finally(() => {
      if (!c.signal.aborted) setLoadingLatest(false);
    });

  return () => c.abort();
}, [latestAttempt]);

  useEffect(() => {
    if (!id) return;
    const c = new AbortController();
    let timer;
    async function poll() {
      try {
        const j = await request("/analyses/" + id, { signal: c.signal });
        if (c.signal.aborted) return;
        if (j.analysis_id !== id || !Object.hasOwn(statusText, j.status))
          throw Error("Analiz yanıtı eşleşmedi.");
        setJob(j);
        setProblem("");
        if (["pending", "running"].includes(j.status))
          timer = setTimeout(poll, 1200);
      } catch (e) {
        if (!c.signal.aborted) setProblem(e.message);
      }
    }
    poll();
    return () => {
      c.abort();
      clearTimeout(timer);
    };
  }, [id, attempt]);
  function imported(next) {
    if (!next) return;

    setJob(null);
    setProblem("");
    setId(next);
    retry((x) => x + 1);
  }
  const available = job?.analysis_id === id &&         ready(job?.status);
  if (loadingLatest || latestError) {
  return (
    <main className="flex-1 grid place-items-center p-5">
      <div className="box space-y-4" role="status">
        <p>
          {latestError || "Son analiz sorgulanıyor…"}
        </p>
        {latestError && (
          <button
            className="secondary"
            onClick={() => retryLatest((x) => x + 1)}
          >
            Tekrar dene
          </button>
        )}
        <form onSubmit={logout}>
          <button className="secondary">Çıkış yap</button>
        </form>
      </div>
    </main>
  );
}
  return (
    <>
      <Header
        activeTab={tab}
        onTabChange={setTab}
        currentRole={{ canViewSystemManagement: admin }}
        user={user}
        logout={logout}
      />
      <main className="flex-1 min-h-0 w-full max-w-[1536px] mx-auto px-5 py-5 space-y-4 overflow-y-auto">
        {error && <p role="alert">{error}</p>}
        {id && tab !== "systemManagement" && (
          <div
            className="bg-white border border-slate-200 rounded-lg px-4 py-2 flex flex-wrap items-center gap-4 text-sm"
            role="status"
          >
            <strong>Analiz #{id}</strong>
            {problem || statusText[job?.status] || "Durum sorgulanıyor…"}
            {available && <span>{job.analyzed_subscriber_count} abone</span>}
            {job?.error_message && <span>{job.error_message}</span>}
            {problem && (
              <button className="secondary" onClick={() => retry(attempt + 1)}>
                Tekrar dene
              </button>
            )}
            {available && job.resources && (
              <span>
                Kullanılabilir{" "}
                {Number(job.resources.remaining_budget_try).toLocaleString(
                  "tr-TR",
                  { style: "currency", currency: "TRY" },
                )}{" "}
                · {job.resources.remaining_support_slots} hak
              </span>
            )}
            {available && tab === "dataUpload" && (
              <button
                className="primary ml-auto"
                onClick={() => setTab("subscribers")}
              >
                Aboneleri göster
              </button>
            )}
          </div>
        )}
        <div hidden={tab !== "dataUpload"}>
          <DataUploadView onImported={imported} />
          <form
            className="box flex gap-3 items-center flex-wrap"
            onSubmit={(e) => {
              e.preventDefault();
              imported(e.currentTarget.elements.run.value);
              setTab("subscribers");
            }}
          >
            <label>
              Önceki analiz numarası{" "}
              <input
                name="run"
                required
                pattern="[1-9][0-9]*"
                inputMode="numeric"
                className="field w-36"
              />
            </label>
            <button className="secondary">Analizi aç</button>
          </form>
        </div>
        {tab === "systemManagement" && admin && <SystemManagementView />}
        {!["dataUpload", "systemManagement"].includes(tab) &&
          (!id ? (
            <div className="box">
              Analiz sonuçları için önce CSV yükleyin.{" "}
              <button
                className="secondary"
                onClick={() => setTab("dataUpload")}
              >
                Veri Yükle
              </button>
            </div>
          ) : (
            available &&
            (tab === "subscribers" ? (
              <SubscribersView
                updateBudget={() => retry((x) => x + 1)}
                key={id}
                analysisId={id}
                canDecide={user.role === "Müşteri İlişkileri Yetkilisi"}
              />
            ) : (
              <InterventionsView
                key={tab + id}
                analysisId={id}
                preview={tab === "outcomePreview"}
              />
            ))
          ))}
      </main>
    </>
  );
}
