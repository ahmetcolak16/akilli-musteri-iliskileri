import { useCallback, useEffect, useState } from "react";
import { request, ready, statusText } from "./api/client";
import Header from "./components/Header";
import SubscribersView from "./components/SubscribersView";
import DataUploadView from "./components/DataUploadView";
import InterventionsView from "./components/InterventionsView";
import SystemManagementView from "./components/SystemManagementView";
import GuidedTour from "./components/GuidedTour";
import { shouldOpenTour, markTourSeen } from "./tourPreference.js";
import { loadWorkspace, getAnalysis } from "./api/workspace.js";

function StartupScreen() {
  return (
    <main className="flex-1 grid place-items-center p-5" aria-busy="true">
      <p className="startup-message text-sm" role="status">Uygulama hazırlanıyor…</p>
    </main>
  );
}

export default function App() {
  const [user, setUser] = useState(null),
    [checkingSession, setCheckingSession] = useState(true),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [startup, setStartup] = useState(null);
  const [startupAttempt, retryStartup] = useState(0);
  useEffect(() => {
    const c = new AbortController();
    function reset() {
      setUser(null);
      setStartup(null);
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
        if (!c.signal.aborted) setCheckingSession(false);
      });
    return () => {
      c.abort();
      window.removeEventListener("session-lost", reset);
    };
  }, []);
  useEffect(() => {
    if (!user || checkingSession) return;
    const c = new AbortController();
    loadWorkspace(request, c.signal)
      .then((data) => {
        if (!c.signal.aborted) setStartup({ user, data });
      })
      .catch((e) => {
        if (!c.signal.aborted) setStartup({ user, error: e.message });
      });
    return () => c.abort();
  }, [user, checkingSession, startupAttempt]);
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
      setStartup(null);
      setUser(user ? null : result);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  if (checkingSession || (user && startup?.user !== user)) return <StartupScreen />;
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
            {busy ? "Giriş yapılıyor…" : "Giriş yap"}
          </button>
        </form>
      </main>
    );
  if (startup.error)
    return (
      <main className="flex-1 grid place-items-center p-5">
        <div className="box space-y-4">
          <p role="alert">{startup.error}</p>
          <button className="secondary" disabled={busy} onClick={() => {
            setStartup(null);
            retryStartup((x) => x + 1);
          }}>Tekrar dene</button>
          <form onSubmit={auth}>
            <button className="secondary" disabled={busy}>Çıkış yap</button>
          </form>
          {error && <p role="alert">{error}</p>}
        </div>
      </main>
    );
  return <Workspace key={user.user_id} user={user} logout={auth} error={error} initial={startup.data} />;
}

function Workspace({ user, logout, error, initial }) {
  const [id, setId] = useState(initial.id);
  const [tab, setTab] = useState(initial.id ? "subscribers" : "dataUpload");
  const [job, setJob] = useState(initial.job),
    [problem, setProblem] = useState(initial.problem),
    [attempt, retry] = useState(0);
  const admin = user.role === "Sistem Yöneticisi";
  const [tourOpen, setTourOpen] = useState(() => shouldOpenTour(user));
  useEffect(() => {
    if (tourOpen) markTourSeen(user);
  }, [tourOpen, user]);
  const [tourSignal, setTourSignal] = useState(null);
  const notifyTour = useCallback((type) => setTourSignal({ type }), []);
  function navigate(nextTab) {
    setTab(nextTab);
    notifyTour(`tab:${nextTab}`);
  }
  function closeTour() {
    setTourOpen(false);
    requestAnimationFrame(() => document.getElementById("helpToggle")?.focus({ preventScroll: true }));
  }

  useEffect(() => {
    if (!id) return;
    // The initial status was already loaded before rendering the workspace.
    if (attempt === 0 && initial.job && !["pending", "running"].includes(initial.job.status)) return;
    const c = new AbortController();
    let timer;
    async function poll() {
      try {
        const j = await getAnalysis(request, id, c.signal);
        if (c.signal.aborted) return;
        setJob(j);
        setProblem("");
        if (["pending", "running"].includes(j.status))
          timer = setTimeout(poll, 1200);
      } catch (e) {
        if (!c.signal.aborted) setProblem(e.message);
      }
    }
    if (attempt === 0 && initial.job) timer = setTimeout(poll, 1200);
    else poll();
    return () => {
      c.abort();
      clearTimeout(timer);
    };
  }, [id, attempt, initial]);
  function imported(next) {
    if (!next) return;

    setJob(null);
    setProblem("");
    setId(next);
    retry((x) => x + 1);
  }
  const available = job?.analysis_id === id &&         ready(job?.status);
  return (
    <>
      <Header
        activeTab={tab}
        onTabChange={navigate}
        onHelp={() => setTourOpen(true)}
        currentRole={{ canViewSystemManagement: admin }}
        user={user}
        logout={logout}
      />
      <main className="flex-1 min-h-0 w-full px-5 lg:px-8 py-5 space-y-4 overflow-y-auto">
        {error && <p role="alert">{error}</p>}
        {id && tab !== "systemManagement" && (
          <div
            className="analysis-status bg-white border border-slate-200 rounded-lg px-4 py-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-sm"
            role="status"
          >
            <span className="font-semibold text-slate-900">Analiz #{id}</span>
            <span className={`analysis-state ${job?.status === "completed" && !problem ? "bg-emerald-50 text-emerald-700" : job?.status === "completed_with_errors" ? "bg-amber-50 text-amber-700" : "bg-slate-100 text-slate-700"}`}>
              <span className="analysis-state-dot" aria-hidden="true" />
              {problem || statusText[job?.status] || "Durum sorgulanıyor…"}
            </span>
            {available && <span className="text-slate-600"><b className="text-slate-800">{job.analyzed_subscriber_count}</b> abone</span>}
            {job?.error_message && <span>{job.error_message}</span>}
            {problem && (
              <button className="secondary" onClick={() => retry(attempt + 1)}>
                Tekrar dene
              </button>
            )}
            {available && job.resources && (
              <div className="analysis-resources" aria-label="Analiz kaynakları">
                {[
                  ["Başlangıç bütçesi", job.resources.initial_budget_try],
                  ["Ayrılan bütçe", job.resources.reserved_budget_try],
                  ["Harcanan bütçe", job.resources.consumed_budget_try],
                  ["Kullanılabilir bütçe", job.resources.remaining_budget_try],
                ].map(([label, amount], index) => (
                  <div key={label} className={`analysis-resource ${index === 3 ? "analysis-resource-available bg-blue-50" : ""}`}>
                    <span className="text-slate-500">{label}</span>
                    <strong className={`tabular-nums ${index === 3 ? "text-blue-700" : "text-slate-900"}`}>
                      {Number(amount).toLocaleString("tr-TR", { style: "currency", currency: "TRY" })}
                    </strong>
                  </div>
                ))}
                <div className="analysis-resource analysis-resource-support">
                  <span className="text-slate-500">Kalan destek hakkı</span>
                  <strong className="text-slate-900 tabular-nums">{job.resources.remaining_support_slots}</strong>
                </div>
              </div>
            )}
          </div>
        )}
        <div hidden={tab !== "dataUpload"}>
          <DataUploadView onImported={imported} onTourEvent={notifyTour} />
          <form
            className="box flex gap-3 items-center flex-wrap"
            onSubmit={(e) => {
              e.preventDefault();
              imported(e.currentTarget.elements.run.value);
              navigate("subscribers");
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
                onClick={() => navigate("dataUpload")}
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
                onTourEvent={notifyTour}
                canDecide={user.role === "Müşteri İlişkileri Yetkilisi"}
              />
            ) : (
              <InterventionsView
                key={tab + id}
                analysisId={id}
                preview={tab === "outcomePreview"}
                onTourEvent={notifyTour}
              />
            ))
          ))}
      </main>
      {tourOpen && <GuidedTour
        admin={admin}
        activeTab={tab}
        available={available}
        signal={tourSignal}
        onNavigate={navigate}
        onClose={closeTour}
      />}
    </>
  );
}
