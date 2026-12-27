import { useState, useEffect, useRef } from "react";
import { request } from "../api/client";
import { detail, reviewPath, decisionRequest, splitRecommendationRationale } from "../api/adapters";

const CONFIRM_WINDOW_MS = 4000;

function DecisionCountdown({ seconds }) {
  return (
    <>
      <svg className="decision-countdown" aria-hidden="true">
        <rect className="decision-countdown-track" pathLength="100" />
        <rect className="decision-countdown-progress" pathLength="100" />
      </svg>
      <span className="decision-seconds" aria-hidden="true">{seconds} sn</span>
    </>
  );
}

export default function SubscriberDetailPanel({
  id,
  summary,
  onTourEvent,
  analysisId,
  canDecide,
  onClose,
  refresh,
}) {
  const [row, setRow] = useState(null),
    [error, setError] = useState(""),
    [attempt, reload] = useState(0),
    [loading, setLoading] = useState(true),
    [detailValid, setDetailValid] = useState(false);
  const [armed, arm] = useState(null),
    [seconds, setSeconds] = useState(Math.ceil(CONFIRM_WINDOW_MS / 1000)),
    [saving, setSaving] = useState(false);
  const locked = useRef(false),
    timer = useRef();
  const path = "/results/" + id;
  useEffect(() => {
    const c = new AbortController();
    request(path, { signal: c.signal })
      .then((x) => {
        if (c.signal.aborted) return;
        if (x.analysis_result_id !== id || x.analysis_id !== analysisId)
          throw Error("Sonuç kimliği eşleşmedi.");
        setRow(detail(x));
        setDetailValid(true);
        onTourEvent?.("detail-ready");
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => {
      c.abort();
      clearTimeout(timer.current);
    };
  }, [id, analysisId, attempt]);
  useEffect(() => {
    if (loading || !detailValid || !reviewPath(row, id)) return;
    let closed = false,
      frame;
    function review() {
      if (closed || document.hidden) return;
      document.removeEventListener("visibilitychange", review);
      request(path + "/review", { method: "PUT" })
        .then(() => {
          refresh();
          if (!closed) setRow((old) => old && { ...old, reviewed: true });
        })
        .catch((e) => {
          if (!closed) setError("İnceleme kaydedilemedi. " + e.message);
        });
    }
    frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        if (document.hidden)
          document.addEventListener("visibilitychange", review);
        else review();
      });
    });
    return () => {
      closed = true;
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", review);
    };
  }, [row?.id, row?.reviewed, id, loading, detailValid]);
  useEffect(() => {
    if (!armed) return;
    const tick = () => setSeconds(Math.max(0, Math.ceil((armed.until - performance.now()) / 1000)));
    tick();
    const interval = setInterval(tick, 100);
    return () => clearInterval(interval);
  }, [armed]);
  function reset() {
    clearTimeout(timer.current);
    arm(null);
    setLoading(true);
    setDetailValid(false);
    reload((x) => x + 1);
  }
  async function choose(decision) {
    if (locked.current || loading || !detailValid || !canDecide || !row?.canDecide) return;
    clearTimeout(timer.current);
    if (armed?.decision !== decision || performance.now() >= armed.until) {
      setSeconds(Math.ceil(CONFIRM_WINDOW_MS / 1000));
      arm({ decision, until: performance.now() + CONFIRM_WINDOW_MS });
      timer.current = setTimeout(() => arm(null), CONFIRM_WINDOW_MS);
      return;
    }
    locked.current = true;
    setSaving(true);
    arm(null);
    setError("");
    try {
      const req = decisionRequest(row, decision);
      await request(req.url.slice(4), {
        method: req.method,
        body: { decision },
      });
      setRow((old) => ({ ...old, decision, canDecide: false }));
      onTourEvent?.("decision-recorded");
    } catch (e) {
      setError(e.message + " Karar durumunu kontrol edin.");
      reset();
    } finally {
      locked.current = false;
      setSaving(false);
      refresh(true);
    }
  }
  const l = row?.loyalty;
  const recommendationReason = splitRecommendationRationale(row?.rationale);
  const visible = row || (summary?.id === id ? summary : null);
  return (
    <aside
      id="detailPanel"
      className="box subscriber-detail min-w-0 break-words"
      aria-busy={loading}
    >
      <div className="detail-header flex justify-between items-start gap-3">
        <div>
          <h2 className="font-semibold text-xl text-slate-900">{visible?.name || "Abone detayı"}</h2>
          {visible && (
            <p className="text-xs text-slate-500 mt-1">
              {visible.plan} · {visible.subscriberId} ·{" "}
              {visible.reviewed ? "İncelendi" : "İncelenmedi"}
            </p>
          )}
        </div>
        <button
          className="detail-close secondary"
          aria-label="Detayı kapat"
          onClick={onClose}
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" strokeLinecap="round"/></svg>
        </button>
      </div>
      {error && (
        <div role="alert">
          {error}{" "}
          <button
            className="underline"
            disabled={saving || loading}
            onClick={() => {
              setError("");
              reset();
            }}
          >
            Yenile
          </button>
        </div>
      )}
      {visible && (
        <section className={`detail-risk ${visible.riskLevel === "Yüksek" ? "bg-rose-50 text-rose-700 border-rose-200" : visible.riskLevel === "Orta" ? "bg-amber-50 text-amber-700 border-amber-200" : visible.riskLevel === "Düşük" ? "bg-emerald-50 text-emerald-700 border-emerald-200" : "bg-slate-50 text-slate-700 border-slate-200"}`}>
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <h3 className="flex items-center gap-2"><span className="analysis-state-dot" aria-hidden="true" />{visible.badgeText}</h3>
            {visible.riskLevel && <strong className="text-xl tabular-nums">{visible.probability}</strong>}
          </div>
          {(visible.riskSignals?.length > 0 || visible.signal) && <ul className="detail-signals text-slate-700">
            {(visible.riskSignals?.length ? visible.riskSignals : [visible.signal]).map((r, i) => <li key={i}>{r}</li>)}
          </ul>}
        </section>
      )}
      {!row && loading && (
        <div className="detail-loading space-y-4" role="status" aria-label="Abone ayrıntıları yükleniyor">
          <section aria-hidden="true">
            <h3 className="detail-section-title">Son destek mesajı</h3>
            <div className="detail-placeholder h-12 mt-2" />
          </section>
          <section aria-hidden="true">
            <h3 className="detail-section-title">Sadakat göstergeleri</h3>
            <div className="detail-metrics mt-2">
              {Array.from({ length: 4 }, (_, i) => <div key={i} className="detail-placeholder h-20" />)}
            </div>
          </section>
          <section aria-hidden="true">
            <h3 className="detail-section-title">Müdahale önerisi</h3>
            <div className="detail-placeholder h-24 mt-2" />
          </section>
        </div>
      )}
      {row && loading && <p className="text-xs text-slate-500" role="status">Ayrıntılar güncelleniyor…</p>}
      {row && (
        <>
          <section className="detail-section">
            <h3 className="detail-section-title">Son destek mesajı</h3>
            <p className="detail-quote bg-slate-50 text-slate-700 select-text">{row.quote || "Destek mesajı yok"}</p>
            <div className="flex flex-wrap gap-2">
              <span className="detail-chip bg-slate-100 text-slate-700">
                {row.classificationFailed ? "Sınıflandırma başarısız" : row.messageClass || "Sınıflandırılmadı"}
              </span>
              <span className={`detail-chip ${row.cancellationIntent === true ? "bg-rose-50 text-rose-700" : "bg-slate-100 text-slate-700"}`}>
                İptal niyeti {row.cancellationIntent === null ? "belirlenemedi" : row.cancellationIntent ? "var" : "yok"}
              </span>
            </div>
          </section>
          <section className="detail-section">
            <h3 className="detail-section-title">Sadakat göstergeleri</h3>
            {l ? (
              <>
                <div className="detail-metrics">
                  <div className="detail-metric bg-slate-50 border-slate-200"><span>Kullanım sürekliliği</span><strong>{l.usageScore}<small>/100</small></strong><span>{l.trend}</span></div>
                  <div className="detail-metric bg-slate-50 border-slate-200"><span>Sadakat puanı</span><strong>{l.score ?? "—"}</strong></div>
                  <div className="detail-metric bg-slate-50 border-slate-200"><span>Abonelik süresi</span><strong>{l.subscriptionMonths} <small>ay</small></strong></div>
                  <div className="detail-metric bg-slate-50 border-slate-200"><span>Ödeme düzeni</span><b>{l.paymentStatus}</b>{l.recentPayments > 0 && <span>{l.onTimePayments}/{l.recentPayments} zamanında</span>}</div>
                </div>
                {row.usageChange && <p className="text-xs text-slate-500 mt-2 leading-relaxed">{row.usageChange}</p>}
              </>
            ) : (
              <p className="text-slate-500">Sadakat hesaplanamadı.</p>
            )}
          </section>
          <section className="detail-recommendation border-blue-100" aria-labelledby="recommendationTitle">
            <div className="recommendation-heading bg-blue-50">
              <h3 id="recommendationTitle" className="detail-section-title text-blue-700">Müdahale önerisi</h3>
              <p className="recommendation-offer text-slate-900">{row.recommendation || "Müdahale önerisi yok"}</p>
            </div>
            {(recommendationReason.reason || recommendationReason.constraint) && (
              <div className="recommendation-body bg-white">
                {recommendationReason.reason && (
                  <div>
                    <h4 className="recommendation-label text-slate-700">Gerekçe</h4>
                    <p className="recommendation-explanation text-slate-700">{recommendationReason.reason}</p>
                  </div>
                )}
                {recommendationReason.constraint && (
                  <div className="recommendation-constraint bg-slate-50 border-slate-200">
                    <div className="flex items-center gap-1.5 text-slate-700">
                      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01" strokeLinecap="round" /></svg>
                      <h4 className="recommendation-label">Kaynak kısıtı</h4>
                    </div>
                    <p className="recommendation-explanation text-slate-700">{recommendationReason.constraint}</p>
                  </div>
                )}
              </div>
            )}
          </section>
          {row.decision ? (
            <strong role="status" className={`detail-decision-status ${row.decision === "approved" ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"}`}>
              {row.decision === "approved"
                ? "Öneri onaylandı"
                : "Öneri reddedildi"}
            </strong>
          ) : row.canDecide && canDecide ? (
            <div className="detail-actions">
              <div className="grid grid-cols-2 gap-2">
              {["approved", "rejected"].map((d) => {
                const awaitingConfirmation = armed?.decision === d;
                const label = awaitingConfirmation
                  ? d === "approved" ? "Onaylamak için tekrar bas" : "Reddetmek için tekrar bas"
                  : d === "approved" ? "Onayla" : "Reddet";
                return (
                  <button
                    key={d}
                    type="button"
                    disabled={saving || loading || !detailValid}
                    className={`decision-button ${d === "approved" ? "primary decision-approve" : "secondary text-rose-700 decision-reject"} ${awaitingConfirmation ? "decision-armed" : ""}`}
                    style={{ "--decision-duration": `${CONFIRM_WINDOW_MS}ms` }}
                    onClick={() => choose(d)}
                  >
                    <span className="decision-label">{label}</span>
                    {awaitingConfirmation && <DecisionCountdown key={armed.until} seconds={seconds} />}
                  </button>
                );
              })}
              </div>
              <small className="block mt-2 text-slate-500 leading-relaxed">
                Karar kesindir. Dört saniye içinde aynı düğmeye tekrar basın.
              </small>
            </div>
          ) : (
            row.recommendation && (
              <p>
                {!row.canDecide
                  ? "Öneri güncelliğini yitirdi."
                  : "Kararı müşteri ilişkileri yetkilisi verebilir."}
              </p>
            )
          )}
        </>
      )}
    </aside>
  );
}
