import { useState, useEffect } from "react";
import { request, query } from "../api/client";
import OutcomePreviewView from "./OutcomePreviewView";

const labels = ["Geri döndü", "Dönmedi", "Sonuç bekliyor"];
const colors = ["#059669", "#dc2626", "#d97706"];
const date = (x) =>
  x ? new Date(x).toLocaleDateString("tr-TR") : "Belirlenmedi";
export default function InterventionsView({ analysisId, preview, onTourEvent }) {
  const [page, setPage] = useState(1),
    [filter, setFilter] = useState(""),
    [data, setData] = useState(),
    [attempt, retry] = useState(0);
  const url =
    "/analyses/" +
    analysisId +
    "/outcomes" +
    query({ page, page_size: 6, outcome_status: filter });
  useEffect(() => {
    const c = new AbortController();
    request(url, { signal: c.signal })
      .then((x) => {
        if (!c.signal.aborted) setData({ ...x, url });
      })
      .catch((e) => {
        if (!c.signal.aborted) setData({ error: e.message, url });
      });
    return () => c.abort();
  }, [url, attempt]);
  const s = data?.summary;
  const counts = s
    ? [s.returned_count, s.not_returned_count, s.pending_count]
    : [];
  const total = counts.reduce((a, b) => a + b, 0);
  const values = [...counts, total];
  return (
    <section
      id={preview ? "outcomePreviewView" : "interventionsView"}
      className="space-y-4"
    >
      <div className="flex justify-between gap-3 items-center flex-wrap">
        <h1 className="text-2xl font-bold">
          {preview ? "Sonuç Önizleme" : "Müdahale Sonuçları"}
        </h1>
        <div className="flex gap-2">
          {!preview && (
            <select
              aria-label="Takip durumu"
              className="field"
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">Tüm sonuçlar</option>
              {labels.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          )}
          <button
            className="secondary"
            onClick={() => {
              setData(null);
              retry(attempt + 1);
            }}
          >
            Yenile
          </button>
        </div>
      </div>
      {data?.url !== url ? (
        <p>Yükleniyor…</p>
      ) : data.error ? (
        <p role="alert">{data.error}</p>
      ) : (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            {[...labels, "Onaylanan teklifler"].map((l, i) => (
              <div key={l} className="box">
                <span>{l}</span>
                <div
                  className="text-3xl font-bold mt-2"
                  style={{ color: colors[i] }}
                >
                  {values[i]}
                </div>
              </div>
            ))}
          </div>
          {data.items.some((x) => x.is_simulated_scenario) && (
            <p className="text-sm text-slate-500">Sonuçlar önceden tanımlı sentetik senaryolardır; gerçek müşteri davranışını veya müdahale başarısını ölçmez.</p>
          )}
          {preview ? (
            <OutcomePreviewView
              counts={counts}
              total={total}
              labels={labels}
              colors={colors}
            />
          ) : (
            <div className="grid lg:grid-cols-4 gap-4 items-start">
              <div className="lg:col-span-3 space-y-3">
                <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-4 items-start">
                  {data.items.map((x) => (
                    <article key={x.outcome_id} className="box space-y-3">
                      <div>
                        <h3 className="text-base">{x.full_name}</h3>
                        <small>
                          {x.subscription_plan} · {x.subscriber_id}
                        </small>
                      </div>
                      <strong
                        style={{
                          color: colors[labels.indexOf(x.outcome_status)],
                        }}
                      >
                        {x.outcome_status}
                      </strong>
                      <p>{x.offer_title}</p>
                      {x.is_simulated_scenario && (
                        <b className="text-xs">Sentetik senaryo</b>
                      )}
                      <details className="followup-details" onToggle={(event) => {
                        if (event.currentTarget.open) onTourEvent?.("followup-opened");
                      }}>
                        <summary className="followup-summary bg-slate-50 border-slate-200 text-slate-700 hover:bg-slate-50">
                          <span className="flex items-center gap-2">
                            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true"><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01" strokeLinecap="round"/></svg>
                            Takip ayrıntıları
                          </span>
                          <svg className="followup-chevron" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="m6 9 6 6 6-6" strokeLinecap="round" strokeLinejoin="round"/></svg>
                        </summary>
                        <dl className="followup-data">
                          <div><dt>Başlangıç</dt><dd>{date(x.followup_started_at)}</dd></div>
                          <div><dt>Bitiş</dt><dd>{date(x.followup_ends_at)}</dd></div>
                          {x.resolved_at && <div><dt>Sonuç kayıt tarihi</dt><dd>{date(x.resolved_at)}</dd></div>}
                          <div><dt>Giriş sayısı</dt><dd>{x.followup_window_logins ?? "—"}</dd></div>
                          <div><dt>Yeniden abone oldu mu?</dt><dd>{x.resubscribed_in_followup == null ? "—" : x.resubscribed_in_followup ? "Evet" : "Hayır"}</dd></div>
                        </dl>
                      </details>
                    </article>
                  ))}
                </div>
                {!data.total && (
                  <p className="box">Bu seçimde takip kaydı yok.</p>
                )}
                <div className="flex justify-center gap-3 items-center text-sm">
                  <button
                    className="secondary"
                    disabled={page === 1}
                    onClick={() => setPage(page - 1)}
                  >
                    Önceki
                  </button>
                  {page} / {Math.max(1, Math.ceil(data.total / 6))}
                  <button
                    className="secondary"
                    disabled={page * 6 >= data.total}
                    onClick={() => setPage(page + 1)}
                  >
                    Sonraki
                  </button>
                </div>
              </div>
              <aside className="box space-y-4">
                <h3>Tüm takipler</h3>
                <div
                  className="w-36 h-36 rounded-full mx-auto grid place-items-center"
                  style={{
                    background: total
                      ? "conic-gradient(#059669 0 " +
                        (100 * counts[0]) / total +
                        "%,#dc2626 0 " +
                        (100 * (counts[0] + counts[1])) / total +
                        "%,#d97706 0)"
                      : "#cbd5e1",
                  }}
                >
                  <b className="rounded-full bg-white w-24 h-24 grid place-items-center text-2xl">
                    {total}
                  </b>
                </div>
                {labels.map((l, i) => (
                  <div className="flex justify-between" key={l}>
                    <span>{l}</span>
                    <b style={{ color: colors[i] }}>{counts[i]}</b>
                  </div>
                ))}
              </aside>
            </div>
          )}
        </>
      )}
    </section>
  );
}
