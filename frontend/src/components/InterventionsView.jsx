import { useState, useEffect } from "react";
import { request, query } from "../api/client";
import OutcomePreviewView from "./OutcomePreviewView";

const labels = ["Geri döndü", "Dönmedi", "Sonuç bekliyor"];
const colors = ["#059669", "#dc2626", "#d97706"];
const date = (x) =>
  x ? new Date(x).toLocaleDateString("tr-TR") : "Belirlenmedi";
export default function InterventionsView({ analysisId, preview }) {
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
          {preview ? (
            <OutcomePreviewView
              counts={counts}
              total={total}
              labels={labels}
              colors={colors}
              simulated={data.items.some((x) => x.is_simulated_scenario)}
            />
          ) : (
            <div className="grid lg:grid-cols-4 gap-4 items-start">
              <div className="lg:col-span-3 space-y-3">
                <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-4">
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
                      <details>
                        <summary className="cursor-pointer">
                          Takip ayrıntıları
                        </summary>
                        <p>Başlangıç {date(x.followup_started_at)}</p>
                        <p>Bitiş {date(x.followup_ends_at)}</p>
                        <p>Giriş sayısı {x.followup_window_logins ?? "—"}</p>
                        <p>
                          Yeniden abone oldu mu?{" "}
                          {x.resubscribed_in_followup == null
                            ? "—"
                            : x.resubscribed_in_followup
                              ? "Evet"
                              : "Hayır"}
                        </p>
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
