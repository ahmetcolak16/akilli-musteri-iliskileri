import { useEffect, useRef, useState } from "react";
import FilterDropdown from "./FilterDropdown";
import SubscriberDetailPanel from "./SubscriberDetailPanel";

const PAGE_SIZE = 6;

const REVIEW_OPTIONS = ["Tümü", "İncelenmedi", "İncelendi"];
const RISK_OPTIONS = ["Tümü", "Yüksek Risk", "Orta Risk", "Düşük Risk"];
const PROB_OPTIONS = ["Azalan", "Artan"];
const DATE_OPTIONS = [
  "Herhangi bir gün",
  "Kayıt günü",
  "Son 7 gün",
  "Son 30 gün",
];

const RISK_STYLES = {
  Yüksek: {
    barBg: "bg-[#b91c1c]",
    text: "text-[#dc2626]",
    dotBg: "bg-[#dc2626]",
  },
  Orta: {
    barBg: "bg-[#d97706]",
    text: "text-[#d97706]",
    dotBg: "bg-[#d97706]",
  },
  Düşük: {
    barBg: "bg-[#047857]",
    text: "text-[#047857]",
    dotBg: "bg-[#047857]",
  },
};

function buildPageList(currentPage, pageCount) {
  if (pageCount <= 7) {
    return Array.from({ length: pageCount }, (_, index) => index + 1);
  }
  if (currentPage <= 4) {
    return [1, 2, 3, 4, 5, null, pageCount];
  }
  if (currentPage >= pageCount - 3) {
    return [
      1,
      null,
      pageCount - 4,
      pageCount - 3,
      pageCount - 2,
      pageCount - 1,
      pageCount,
    ];
  }
  return [
    1,
    null,
    currentPage - 1,
    currentPage,
    currentPage + 1,
    null,
    pageCount,
  ];
}

import { request, query } from "../api/client";
import { subscriber } from "../api/adapters";
export default function SubscribersView({
  analysisId,
  canDecide,
  updateBudget,
}) {
  const [searchQuery, setSearchQuery] = useState("");
  const [reviewFilter, setReviewFilter] = useState("Tümü");
  const [riskFilter, setRiskFilter] = useState("Tümü");
  const [probSort, setProbSort] = useState("Azalan");
  const [dateFilter, setDateFilter] = useState("Herhangi bir gün");
  const [currentPage, setCurrentPage] = useState(1);
  const [openDropdown, setOpenDropdown] = useState(null);
  const [emptyTopOffset, setEmptyTopOffset] = useState(40);
  const filtersGroupRef = useRef(null);
  const tableRef = useRef(null);
  const tableHeadRef = useRef(null);
  const tableBodyRef = useRef(null);
  const paginationRef = useRef(null);
  const shouldFocusCurrentPageRef = useRef(false);

  // Close open filter dropdown on click outside or Escape
  useEffect(() => {
    if (!openDropdown) return;

    function handleDocumentClick(event) {
      if (
        filtersGroupRef.current &&
        !filtersGroupRef.current.contains(event.target)
      ) {
        setOpenDropdown(null);
      }
    }

    function handleDocumentKeyDown(event) {
      if (event.key === "Escape") {
        setOpenDropdown(null);
      }
    }

    document.addEventListener("click", handleDocumentClick);
    document.addEventListener("keydown", handleDocumentKeyDown);
    return () => {
      document.removeEventListener("click", handleDocumentClick);
      document.removeEventListener("keydown", handleDocumentKeyDown);
    };
  }, [openDropdown]);

  // Keep empty-state overlay aligned below thead
  useEffect(() => {
    const thead = tableHeadRef.current;
    if (!thead) return;
    const syncOffset = () => setEmptyTopOffset(thead.offsetHeight);
    syncOffset();
    const observer = new ResizeObserver(syncOffset);
    observer.observe(thead);
    return () => observer.disconnect();
  }, []);
  const [selectedId, setSelectedId] = useState(null);
  const [revision, refresh] = useState(0),
    [response, setResponse] = useState(null);
  const [extra, setExtra] = useState({});
  const q = query({
    ...extra,
    page: currentPage,
    page_size: PAGE_SIZE,
    q: searchQuery.trim(),
    review_status: { İncelendi: "reviewed", İncelenmedi: "unreviewed" }[
      reviewFilter
    ],
    risk_level: riskFilter === "Tümü" ? null : riskFilter.split(" ")[0],
    sort: probSort === "Azalan" ? "risk_desc" : "risk_asc",
    last_login_window: {
      "Kayıt günü": "day0",
      "Son 7 gün": "last7",
      "Son 30 gün": "last30",
    }[dateFilter],
  });
  const token = q + "#" + revision;
  const active = response?.token === token ? response : null;
  useEffect(() => {
    const c = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const result = await request(
          "/analyses/" + analysisId + "/subscribers" + q,
          { signal: c.signal },
        );
        if (c.signal.aborted) return;
        if (
          currentPage > 1 &&
          !result.items.length &&
          result.total <= 6 * (currentPage - 1)
        ) {
          setCurrentPage(Math.max(1, Math.ceil(result.total / 6)));
          return;
        }
        setResponse({
          token,
          rows: result.items.map(subscriber),
          total: result.total,
        });
      } catch (e) {
        if (!c.signal.aborted) setResponse({ token, error: e.message });
      }
    }, 120);
    return () => {
      clearTimeout(timer);
      c.abort();
    };
  }, [token, analysisId, q, currentPage]);
  const total = active?.total ?? 0,
    pageCount = Math.max(1, Math.ceil(total / 6)),
    safePage = currentPage;
  const pageSubscribers = active?.rows ?? [],
    hasSubscribers = pageSubscribers.length > 0;
  const activeSelectedId = selectedId,
    isDetailOpen = !!selectedId,
    handleSelectRow = setSelectedId;
  const viewportHeight = 445;
  useEffect(() => {
    if (shouldFocusCurrentPageRef.current) {
      shouldFocusCurrentPageRef.current = false;
      paginationRef.current?.querySelector('[aria-current="page"]')?.focus();
    }
  }, [safePage]);

  function handlePageChange(nextPage) {
    if (nextPage < 1 || nextPage > pageCount || nextPage === safePage) return;
    shouldFocusCurrentPageRef.current = true;
    setSelectedId(null);
    setCurrentPage(nextPage);
  }

  const pageItems = buildPageList(safePage, pageCount);
  const buttonStyle =
    "h-8 shrink-0 rounded-md border text-xs font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600";

  return (
    <section
      className="space-y-4"
      id="subscribersView"
      role="tabpanel"
      aria-labelledby="subscribersTab"
    >
      <div className="flex flex-col xl:flex-row xl:items-center xl:justify-between gap-4 overflow-visible relative z-20">
        <div className="flex flex-wrap items-center gap-6">
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight whitespace-nowrap">
            Abone Kayıp Analizi
          </h1>
          <div className="relative w-full sm:w-80">
            <span className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
              <svg
                className="w-4 h-4"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                viewBox="0 0 24 24"
                aria-hidden="true"
              >
                <path
                  d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </span>
            <input
              className="w-full text-xs sm:text-[13px] pl-9 pr-3 py-1.5 border border-slate-200 rounded-md bg-white text-slate-700 placeholder-slate-400 focus:outline-none focus:ring-1 focus:ring-blue-600 focus:border-blue-600 transition"
              id="searchInput"
              placeholder="Abone adı veya sinyal ara…"
              type="text"
              value={searchQuery}
              onChange={(event) => {
                setSearchQuery(event.target.value);
                setSelectedId(null);
                setCurrentPage(1);
              }}
            />
          </div>
        </div>

        <div
          ref={filtersGroupRef}
          className="flex flex-wrap items-center gap-2.5 overflow-visible"
        >
          <FilterDropdown
            idPrefix="Review"
            prefix="İnceleme durumu"
            value={reviewFilter}
            options={REVIEW_OPTIONS}
            isOpen={openDropdown === "Review"}
            onToggle={() =>
              setOpenDropdown((prev) => (prev === "Review" ? null : "Review"))
            }
            onClose={() => setOpenDropdown(null)}
            onSelect={(val) => {
              setReviewFilter(val);
              setSelectedId(null);
              setCurrentPage(1);
            }}
          />

          <FilterDropdown
            idPrefix="Risk"
            prefix="Risk düzeyi"
            value={riskFilter}
            options={RISK_OPTIONS}
            isOpen={openDropdown === "Risk"}
            onToggle={() =>
              setOpenDropdown((prev) => (prev === "Risk" ? null : "Risk"))
            }
            onClose={() => setOpenDropdown(null)}
            onSelect={(val) => {
              setRiskFilter(val);
              setSelectedId(null);
              setCurrentPage(1);
            }}
          />

          <FilterDropdown
            idPrefix="Prob"
            prefix="Ayrılma Olasılığı"
            value={probSort}
            options={PROB_OPTIONS}
            isOpen={openDropdown === "Prob"}
            onToggle={() =>
              setOpenDropdown((prev) => (prev === "Prob" ? null : "Prob"))
            }
            onClose={() => setOpenDropdown(null)}
            onSelect={(val) => {
              setProbSort(val);
              setSelectedId(null);
              setCurrentPage(1);
            }}
          />

          <FilterDropdown
            idPrefix="Date"
            prefix="Son Giriş"
            value={dateFilter}
            options={DATE_OPTIONS}
            isOpen={openDropdown === "Date"}
            onToggle={() =>
              setOpenDropdown((prev) => (prev === "Date" ? null : "Date"))
            }
            onClose={() => setOpenDropdown(null)}
            onSelect={(val) => {
              setDateFilter(val);
              setSelectedId(null);
              setCurrentPage(1);
            }}
          />
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {Object.entries({
          decision: [
            "Karar",
            ["approved", "Onaylandı"],
            ["rejected", "Reddedildi"],
            ["undecided", "Kararsız"],
          ],
          category: [
            "Mesaj sınıfı",
            ...["Ödeme", "Teknik Sorun", "İptal Talebi", "Diğer"].map((x) => [
              x,
              x,
            ]),
          ],
          cancellation_intent: [
            "İptal niyeti",
            ["true", "Evet"],
            ["false", "Hayır"],
          ],
        }).map(([name, [label, ...opts]]) => (
          <select
            className="field text-xs"
            aria-label={label}
            key={name}
            value={extra[name] || ""}
            onChange={(e) => {
              setSelectedId(null);
              setCurrentPage(1);
              setExtra({ ...extra, [name]: e.target.value });
            }}
          >
            <option value="">{label} · Tümü</option>
            {opts.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        ))}
        {active?.error && (
          <button className="secondary" onClick={() => refresh((x) => x + 1)}>
            Tekrar dene
          </button>
        )}
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        <section
          className="lg:col-span-8 bg-white border border-slate-200 rounded-lg shadow-sm overflow-hidden flex flex-col"
          data-purpose="subscribers-table-card"
        >
          <div className="relative">
            <div
              className="overflow-auto"
              id="subscriberTableViewport"
              style={
                viewportHeight ? { height: `${viewportHeight}px` } : undefined
              }
            >
              <table
                ref={tableRef}
                className="w-full text-left border-collapse"
                id="churnTable"
              >
                <thead ref={tableHeadRef}>
                  <tr className="border-b border-slate-200 text-[11px] font-semibold text-slate-500 uppercase tracking-wider bg-slate-50/75">
                    <th className="py-3 px-5 font-semibold" scope="col">
                      ABONE
                    </th>
                    <th
                      className="py-3 px-4 font-semibold whitespace-nowrap"
                      scope="col"
                    >
                      AYRILMA OLASILIĞI
                    </th>
                    <th className="py-3 px-4 font-semibold" scope="col">
                      RİSK DÜZEYİ
                    </th>
                    <th className="py-3 px-4 font-semibold" scope="col">
                      BAŞLICA RİSK SİNYALİ
                    </th>
                    <th
                      className="py-3 px-5 font-semibold text-right whitespace-nowrap"
                      scope="col"
                    >
                      SON GİRİŞ
                    </th>
                  </tr>
                </thead>
                <tbody
                  ref={tableBodyRef}
                  className="divide-y divide-slate-300 text-[13px]"
                  id="subscriberListBody"
                >
                  {pageSubscribers.map((subscriber) => {
                    const isSelected =
                      isDetailOpen && subscriber.id === activeSelectedId;
                    const riskStyle = RISK_STYLES[subscriber.riskLevel] ?? {
                      text: "text-slate-500",
                      dotBg: "bg-slate-400",
                      barBg: "",
                    };
                    const savedState = subscriber.decision;
                    const decisionClass =
                      savedState === "approved"
                        ? " is-approved"
                        : savedState === "rejected"
                          ? " is-rejected"
                          : "";

                    return (
                      <tr
                        key={subscriber.id}
                        aria-pressed={isSelected ? "true" : "false"}
                        className={`subscriber-row cursor-pointer transition-colors${decisionClass}`}
                        data-id={subscriber.id}
                        role="button"
                        tabIndex={0}
                        onClick={() => handleSelectRow(subscriber.id)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            handleSelectRow(subscriber.id);
                          }
                        }}
                      >
                        <td className="py-3.5 px-5">
                          <div className="font-semibold text-slate-900 leading-snug">
                            {subscriber.name}
                            {subscriber.reviewed && (
                              <span
                                className="ml-1 text-xs text-brand-600"
                                title="İncelendi"
                              >
                                ✓
                              </span>
                            )}
                          </div>
                          <div className="text-[12px] text-slate-400">
                            {subscriber.plan}
                          </div>
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="flex items-center space-x-2.5">
                            <span className="font-bold text-slate-800 min-w-9">
                              {subscriber.probability}
                            </span>
                            <div className="w-20 bg-slate-100 rounded-full h-1.5 overflow-hidden">
                              <div
                                className={`${riskStyle.barBg} h-1.5 rounded-full`}
                                style={{
                                  width: `${subscriber.probabilityVal ?? 0}%`,
                                }}
                              />
                            </div>
                          </div>
                        </td>
                        <td className="py-3.5 px-4 whitespace-nowrap">
                          <div
                            className={`flex items-center space-x-1.5 ${riskStyle.text} font-medium text-xs`}
                          >
                            <span
                              className={`inline-block w-2 h-2 rounded-full ${riskStyle.dotBg}`}
                            />
                            <span>{subscriber.riskLevel ?? "—"}</span>
                          </div>
                        </td>
                        <td className="py-3.5 px-4 text-slate-600 text-[12.5px] leading-tight max-w-[240px]">
                          {subscriber.signal}
                        </td>
                        <td className="py-3.5 px-5 text-right text-slate-500 text-[12.5px] whitespace-nowrap">
                          {subscriber.lastLoginText}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div
              className="pointer-events-none absolute inset-x-0 bottom-0"
              id="subscriberPageEmpty"
              role="status"
              style={{ top: `${emptyTopOffset}px` }}
              hidden={hasSubscribers}
            >
              <p className="grid h-full place-items-center px-5 text-center text-sm text-slate-500">
                {active?.error ||
                  (!active ? "Yükleniyor…" : "Bu sayfada abone yok.")}
              </p>
            </div>
          </div>

          <div className="px-5 py-3.5 border-t border-slate-200 bg-white flex items-center justify-between text-xs text-slate-500">
            <span id="tableCountText">Toplam {total} abone listeleniyor</span>
            <span>
              Sayfa {safePage} / {pageCount}
            </span>
          </div>

          <nav
            className="overflow-x-auto border-t border-slate-200 [scrollbar-width:none]"
            aria-label="Abone listesi sayfaları"
          >
            <div
              ref={paginationRef}
              className="flex w-max min-w-full items-center justify-center gap-1 px-3 py-3"
              id="subscriberPagination"
            >
              <button
                type="button"
                data-page={safePage - 1}
                disabled={safePage === 1}
                className={`${buttonStyle} w-16 border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40 disabled:cursor-default`}
                onClick={() => handlePageChange(safePage - 1)}
              >
                Önceki
              </button>

              {pageItems.map((page, index) => {
                if (page === null) {
                  return (
                    <span
                      key={`ellipsis-${index}`}
                      className="grid h-8 w-8 shrink-0 place-items-center text-xs text-slate-400"
                      aria-hidden="true"
                    >
                      &hellip;
                    </span>
                  );
                }

                const active = page === safePage;
                const style = active
                  ? "border-blue-200 bg-brand-50 text-brand-600"
                  : "border-transparent text-slate-600 hover:bg-slate-50";

                return (
                  <button
                    key={page}
                    type="button"
                    data-page={page}
                    aria-label={`Sayfa ${page}`}
                    aria-current={active ? "page" : undefined}
                    className={`${buttonStyle} w-8 tabular-nums ${style}`}
                    onClick={() => handlePageChange(page)}
                  >
                    {page}
                  </button>
                );
              })}

              <button
                type="button"
                data-page={safePage + 1}
                disabled={safePage === pageCount}
                className={`${buttonStyle} w-16 border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40 disabled:cursor-default`}
                onClick={() => handlePageChange(safePage + 1)}
              >
                Sonraki
              </button>
            </div>
          </nav>
        </section>

        {selectedId ? (
          <SubscriberDetailPanel
            key={selectedId}
            id={selectedId}
            analysisId={analysisId}
            canDecide={canDecide}
            onClose={() => setSelectedId(null)}
            refresh={(decision) => {
              refresh((x) => x + 1);
              if (decision) updateBudget();
            }}
          />
        ) : (
          <aside className="box lg:col-span-4 text-slate-500">
            Ayrıntıları görmek için listeden bir abone seçin.
          </aside>
        )}
      </div>
    </section>
  );
}
