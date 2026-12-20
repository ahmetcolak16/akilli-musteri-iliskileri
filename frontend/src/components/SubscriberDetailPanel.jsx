import { useState, useEffect, useRef } from "react";
import { request } from "../api/client";
import { detail, reviewPath, decisionRequest } from "../api/adapters";

export default function SubscriberDetailPanel({
  id,
  analysisId,
  canDecide,
  onClose,
  refresh,
}) {
  const [row, setRow] = useState(null),
    [error, setError] = useState(""),
    [attempt, reload] = useState(0);
  const [armed, arm] = useState(null),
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
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e.message);
      });
    return () => {
      c.abort();
      clearTimeout(timer.current);
    };
  }, [id, analysisId, attempt]);
  useEffect(() => {
    if (!reviewPath(row, id)) return;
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
  }, [row?.id, row?.reviewed, id]);
  function reset() {
    clearTimeout(timer.current);
    arm(null);
    setRow(null);
    reload((x) => x + 1);
  }
  async function choose(decision) {
    if (locked.current || !canDecide || !row?.canDecide) return;
    clearTimeout(timer.current);
    if (armed?.decision !== decision || performance.now() >= armed.until) {
      arm({ decision, until: performance.now() + 4000 });
      timer.current = setTimeout(() => arm(null), 4000);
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
  return (
    <aside
      id="detailPanel"
      className="box lg:col-span-4 space-y-4 min-w-0 break-words"
    >
      <div className="flex justify-between items-start">
        <div>
          <h2 className="font-bold text-lg">{row?.name || "Abone detayı"}</h2>
          {row && (
            <p className="text-xs text-slate-500">
              {row.plan} · {row.subscriberId} ·{" "}
              {row.reviewed ? "İncelendi" : "İncelenmedi"}
            </p>
          )}
        </div>
        <button
          className="secondary"
          aria-label="Detayı kapat"
          onClick={onClose}
        >
          ×
        </button>
      </div>
      {error && (
        <div role="alert">
          {error}{" "}
          <button
            className="underline"
            disabled={saving}
            onClick={() => {
              setError("");
              reset();
            }}
          >
            Yenile
          </button>
        </div>
      )}
      {!row && !error && "Yükleniyor…"}
      {row && (
        <>
          <div className="bg-slate-50 rounded-lg p-3">
            <strong>
              {row.badgeText} · {row.probability}
            </strong>
            {row.riskSignals?.map((r, i) => (
              <p key={i}>{r}</p>
            ))}
          </div>
          <section>
            <h3>Son destek mesajı</h3>
            <p className="italic select-text my-2">
              {row.quote || "Destek mesajı yok"}
            </p>
            <p>
              {row.classificationFailed
                ? "Sınıflandırma başarısız"
                : row.messageClass || "—"}{" "}
              · İptal niyeti{" "}
              {row.cancellationIntent === null
                ? "belirlenemedi"
                : row.cancellationIntent
                  ? "var"
                  : "yok"}
            </p>
          </section>
          <section>
            <h3>Sadakat göstergeleri</h3>
            {l ? (
              <div className="space-y-1 mt-2">
                <p>
                  Kullanım sürekliliği{" "}
                  <b>
                    {l.usageScore}/100 · {l.trend}
                  </b>
                </p>
                <p className="text-xs text-slate-500">{row.usageChange}</p>
                <p>
                  Abonelik süresi <b>{l.subscriptionMonths} ay</b>
                </p>
                <p>
                  Ödeme düzeni <b>{l.paymentStatus}</b>
                  {l.recentPayments > 0 &&
                    " · " +
                      l.onTimePayments +
                      "/" +
                      l.recentPayments +
                      " zamanında"}
                </p>
                <p>
                  Sadakat puanı <b>{l.score ?? "—"}</b>
                </p>
              </div>
            ) : (
              "Sadakat hesaplanamadı."
            )}
          </section>
          <section className="bg-slate-50 rounded-lg p-3">
            <h3>{row.recommendation || "Müdahale önerisi yok"}</h3>
            <p className="mt-1">{row.rationale}</p>
          </section>
          {row.decision ? (
            <strong role="status">
              {row.decision === "approved"
                ? "Öneri onaylandı"
                : "Öneri reddedildi"}
            </strong>
          ) : row.canDecide && canDecide ? (
            <div className="flex flex-wrap gap-2">
              {["approved", "rejected"].map((d) => (
                <button
                  key={d}
                  disabled={saving}
                  className={
                    d === "approved" ? "primary" : "secondary text-rose-700"
                  }
                  onClick={() => choose(d)}
                >
                  {armed?.decision === d
                    ? d === "approved"
                      ? "Onaylamak için tekrar bas"
                      : "Reddetmek için tekrar bas"
                    : d === "approved"
                      ? "Onayla"
                      : "Reddet"}
                </button>
              ))}
              <small>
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
